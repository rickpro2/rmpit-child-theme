#!/usr/bin/env python3
"""
Auto-sync the built-in "Site Branding" engine (derived from White Label CMS)
into the RMPIT child theme, re-applying the RMPIT rebrand so no vendor naming,
promo links or logos ever leak back in.

Run from the repo root (the GitHub Action does this on the `testing` branch):

    python .github/scripts/sync_site_branding.py            # check + sync if newer
    python .github/scripts/sync_site_branding.py --force    # sync even if not newer
    python .github/scripts/sync_site_branding.py --zip some.zip   # use a local zip

What it does:
  1. Reads the currently embedded version from inc/site-branding.php (WLCMS_VERSION).
  2. Asks wordpress.org for the latest published White Label CMS version.
  3. If it is not newer, it stops (nothing to do).
  4. Otherwise it downloads that version, re-applies the rebrand into ./site-branding,
     bumps the theme version in style.css, updates WLCMS_VERSION, and adds a
     changelog entry in README.md.
  5. It writes a human-readable report (for the pull-request body) and flags
     ANYTHING the rebrand did not recognise, so the reviewer knows to look before
     it is ever merged toward the live site.

The rebrand is intentionally a review step, never an auto-merge: each upstream
release can add new branding surfaces this script has not seen.
"""

import argparse
import io
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile

# --------------------------------------------------------------------------
# Rebrand definition (captured exactly from the hand-made rebrand of 2.7.14).
# Each entry is a plain substring replacement applied to every .php file, so it
# survives upstream whitespace changes and files being moved around.
# --------------------------------------------------------------------------

PLUGIN_SLUG = "white-label-cms"
INFO_API = "https://api.wordpress.org/plugins/info/1.0/%s.json" % PLUGIN_SLUG
USER_AGENT = "rmpit-site-branding-sync"

# (label, old, new)  -- every old is expected to be found; a miss is reported.
REPLACEMENTS = [
    ("admin menu + page title",
     "__('White Label CMS', 'white-label-cms')",
     "__('Site Branding', 'white-label-cms')"),
    ("settings/wizard header (logo image + title)",
     "<h1 class=\"wlcms_page_title\"><img src=\"<?php echo WLCMS_ASSETS_URL ?>images/wlcms-logo.png\"><?php _e(\"White Label CMS\", 'white-label-cms'); ?></h1>",
     "<h1 class=\"wlcms_page_title\"><?php _e(\"Site Branding\", 'white-label-cms'); ?></h1>"),
    ("reset button label",
     "_e('Reset Plugin')",
     "_e('Reset Settings')"),
    ("menus admin heading",
     "_e('White Label CMS Admin', 'white-label-cms')",
     "_e('Site Branding Admin', 'white-label-cms')"),
    ("admin-role phrase (admin bar + menus)",
     "White Label CMS Admins and Super Admins",
     "Site Branding Admins and Super Admins"),
    ("legacy menus heading",
     "_e('White Label CMS Legacy Menus', 'white-label-cms')",
     "_e('Legacy Menus', 'white-label-cms')"),
    ("legacy menus body text",
     "the new White Label CMS Admin to manage",
     "the new Site Branding Admin to manage"),
    ("admin intro sentence",
     "now a White Label CMS Admin. This allows",
     "now a Site Branding Admin. This allows"),
    ("admin 'by selecting' sentence",
     "By selecting a White Label CMS Admin it means",
     "By selecting a Site Branding Admin it means"),
    ("admin settings sentence",
     "the settings for White Label CMS, as it won",
     "these settings, as it won"),
    ("'Learn more' promo link",
     " <a href=\"https://www.videousermanuals.com/white-label-cms/\" target=\"_blank\">Learn more about this feature</a>.",
     ""),
    ("wizard step 1 intro",
     "set up White Label CMS quickly by adding",
     "set up Site Branding quickly by adding"),
]

# Any line whose content matches this is dropped (removes the promo advert include).
ADVERT_INCLUDE_RE = re.compile(r"admin_view\(\s*'parts/advert'\s*\)")

# Distribution files that have no place inside a theme.
DELETE_FILES = [
    "wlcms-plugin.php",
    "uninstall.php",
    "readme.txt",
    "changelog.txt",
    "assets/images/better-wp-clients.jpg",
    "assets/images/better-wp-clients-m.jpg",
    "assets/images/learn-title.jpg",
    "assets/images/wlcms-logo.png",
]
DELETE_DIRS = ["languages"]

# advert.php is kept but emptied (belt-and-braces in case anything still calls it).
ADVERT_STUB = "<?php\n// Promotional advert removed \u2014 this branding is part of the theme.\n"

# I18n: load translations from the theme's own copy instead of wp-content/languages.
I18N_OLD = (
    "        $plugin_rel_path = $domain . '/languages/';\n"
    "        load_plugin_textdomain(\n"
    "            $domain,\n"
    "            false,\n"
    "            $plugin_rel_path\n"
    "        );"
)
I18N_NEW = (
    "        // Embedded in the theme: load the .mo straight from the theme's copy of\n"
    "        // the language files instead of wp-content/languages/plugins/.\n"
    "        if (defined('WLCMS_DIR')) {\n"
    "            $locale = function_exists('determine_locale') ? determine_locale() : get_locale();\n"
    "            $locale = apply_filters('plugin_locale', $locale, $domain);\n"
    "            $mofile = WLCMS_DIR . 'languages/' . $domain . '-' . $locale . '.mo';\n"
    "            if (file_exists($mofile)) {\n"
    "                load_textdomain($domain, $mofile);\n"
    "            }\n"
    "            return;\n"
    "        }\n"
    "        // Fallback: behave like the original standalone plugin.\n"
    "        $plugin_rel_path = $domain . '/languages/';\n"
    "        load_plugin_textdomain(\n"
    "            $domain,\n"
    "            false,\n"
    "            $plugin_rel_path\n"
    "        );"
)

# After rebrand, none of these should remain. If they do, upstream added a new
# branding surface and the reviewer is told about it.
DRIFT_PATTERNS = [
    ("vendor name 'White Label CMS' (user-facing)", re.compile(r"White Label CMS")),
    ("promo domain videousermanuals.com", re.compile(r"videousermanuals")),
    ("vendor logo image wlcms-logo.png", re.compile(r"images/wlcms-logo\.png")),
]

TEXT_EXT = {".php", ".js", ".css", ".txt", ".pot", ".po", ".md", ".json", ".html", ".htm", ".svg"}


def log(msg):
    print(msg, flush=True)


def version_key(v):
    out = []
    for part in re.split(r"[.\-]", v.strip()):
        m = re.match(r"(\d+)", part)
        out.append(int(m.group(1)) if m else 0)
    return out


def read_current_version(repo):
    loader = os.path.join(repo, "inc", "site-branding.php")
    text = open(loader, "r", encoding="utf-8").read()
    m = re.search(r"define\(\s*'WLCMS_VERSION',\s*'([^']+)'\s*\)", text)
    if not m:
        sys.exit("Could not find WLCMS_VERSION in inc/site-branding.php")
    return m.group(1)


def latest_upstream():
    req = urllib.request.Request(INFO_API, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    return data["version"], data["download_link"]


def download_zip(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def extract_plugin(zip_bytes, workdir):
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        z.extractall(workdir)
    folder = os.path.join(workdir, PLUGIN_SLUG)
    if not os.path.isdir(folder):
        # fall back to the first top-level directory in the archive
        entries = [d for d in os.listdir(workdir) if os.path.isdir(os.path.join(workdir, d))]
        if not entries:
            sys.exit("Downloaded archive did not contain a plugin folder")
        folder = os.path.join(workdir, entries[0])
    return folder


def normalise_text_files(root):
    """Store text files with LF endings so release-to-release diffs stay readable."""
    for base, _dirs, files in os.walk(root):
        for name in files:
            ext = os.path.splitext(name)[1].lower()
            if ext not in TEXT_EXT:
                continue
            path = os.path.join(base, name)
            raw = open(path, "rb").read()
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue  # leave anything that is not valid UTF-8 untouched
            if txt and txt[0] == "\ufeff":
                txt = txt[1:]
            txt = txt.replace("\r\n", "\n").replace("\r", "\n")
            open(path, "w", encoding="utf-8", newline="\n").write(txt)


def apply_rebrand(src_plugin, dest):
    warnings = []

    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(src_plugin, dest)
    normalise_text_files(dest)

    # 1. remove distribution files / dirs
    for rel in DELETE_FILES:
        p = os.path.join(dest, rel.replace("/", os.sep))
        if os.path.exists(p):
            os.remove(p)
    for rel in DELETE_DIRS:
        p = os.path.join(dest, rel.replace("/", os.sep))
        if os.path.isdir(p):
            shutil.rmtree(p)

    # 2. substring replacements across every .php file
    found = {label: False for (label, _o, _n) in REPLACEMENTS}
    for base, _dirs, files in os.walk(dest):
        for name in files:
            if not name.endswith(".php"):
                continue
            path = os.path.join(base, name)
            txt = open(path, "r", encoding="utf-8").read()
            orig = txt
            for (label, old, new) in REPLACEMENTS:
                if old in txt:
                    txt = txt.replace(old, new)
                    found[label] = True
            # drop the promo advert include line(s)
            kept = [ln for ln in txt.split("\n") if not ADVERT_INCLUDE_RE.search(ln)]
            txt = "\n".join(kept)
            if txt != orig:
                open(path, "w", encoding="utf-8", newline="\n").write(txt)

    for (label, old, new) in REPLACEMENTS:
        if not found[label] and old not in ("",):
            warnings.append("Rebrand rule not applied (upstream text changed?): %s" % label)

    # 3. empty the advert partial
    advert = os.path.join(dest, "view", "admin", "parts", "advert.php")
    if os.path.exists(advert):
        open(advert, "w", encoding="utf-8", newline="\n").write(ADVERT_STUB)

    # 4. I18n: load translations from the theme copy (best effort)
    i18n = os.path.join(dest, "includes", "classes", "I18n.php")
    if os.path.exists(i18n):
        txt = open(i18n, "r", encoding="utf-8").read()
        if I18N_OLD in txt:
            open(i18n, "w", encoding="utf-8", newline="\n").write(txt.replace(I18N_OLD, I18N_NEW, 1))
        else:
            warnings.append("I18n translation loader not patched (upstream changed I18n.php); "
                            "translations fall back to default behaviour.")

    # 5. drift scan: anything branded that slipped through
    for base, _dirs, files in os.walk(dest):
        for name in files:
            ext = os.path.splitext(name)[1].lower()
            if ext not in TEXT_EXT:
                continue
            path = os.path.join(base, name)
            try:
                txt = open(path, "r", encoding="utf-8").read()
            except UnicodeDecodeError:
                continue
            rel = os.path.relpath(path, dest).replace(os.sep, "/")
            for lineno, line in enumerate(txt.split("\n"), 1):
                for (desc, pat) in DRIFT_PATTERNS:
                    if pat.search(line):
                        warnings.append("Needs review \u2014 %s in site-branding/%s:%d: %s"
                                        % (desc, rel, lineno, line.strip()[:160]))
    return warnings


def bump_theme_version(repo):
    css = os.path.join(repo, "style.css")
    text = open(css, "r", encoding="utf-8").read()
    m = re.search(r"(?m)^(Version:\s*)(\S+)\s*$", text)
    if not m:
        sys.exit("Could not find Version: in style.css")
    current = m.group(2)
    parts = current.split(".")
    if parts[-1].isdigit():
        parts[-1] = str(int(parts[-1]) + 1)
        nxt = ".".join(parts)
    else:
        nxt = current + ".1"
    text = text[:m.start(2)] + nxt + text[m.end(2):]
    open(css, "w", encoding="utf-8", newline="\n").write(text)
    return current, nxt


def update_loader_version(repo, new_version):
    loader = os.path.join(repo, "inc", "site-branding.php")
    text = open(loader, "r", encoding="utf-8").read()
    text = re.sub(r"(define\(\s*'WLCMS_VERSION',\s*')([^']+)('\s*\))",
                  lambda mm: mm.group(1) + new_version + mm.group(3), text, count=1)
    open(loader, "w", encoding="utf-8", newline="\n").write(text)


def update_readme(repo, theme_version, wlcms_version):
    path = os.path.join(repo, "README.md")
    text = open(path, "r", encoding="utf-8").read()
    entry = (
        "= %s =\n"
        "* Updated built-in Site Branding\n"
        "    - Synced the embedded engine to White Label CMS %s\n"
        "    - RMPIT rebrand re-applied automatically (see the pull request for anything to review)\n\n"
        % (theme_version, wlcms_version)
    )
    marker = "### Changelog\n"
    i = text.find(marker)
    if i == -1:
        text = text + "\n### Changelog\n" + entry
    else:
        j = i + len(marker)
        text = text[:j] + entry + text[j:]
    open(path, "w", encoding="utf-8", newline="\n").write(text)


def set_output(key, value):
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write("%s=%s\n" % (key, value))
    else:
        log("OUTPUT %s=%s" % (key, value))


def write_report(path, updated, current_wl, new_wl, theme_from, theme_to, warnings):
    lines = []
    if not updated:
        lines.append("No update: embedded White Label CMS is already at %s." % current_wl)
    else:
        lines.append("## Built-in Site Branding sync")
        lines.append("")
        lines.append("- White Label CMS: **%s \u2192 %s**" % (current_wl, new_wl))
        lines.append("- Theme version (style.css): **%s \u2192 %s**" % (theme_from, theme_to))
        lines.append("- The RMPIT rebrand was re-applied automatically.")
        lines.append("")
        if warnings:
            lines.append("### \u26a0\ufe0f Review needed (%d)" % len(warnings))
            lines.append("")
            lines.append("The sync found things it could not fully handle on its own:")
            lines.append("")
            for w in warnings:
                lines.append("- %s" % w)
            lines.append("")
        else:
            lines.append("### \u2705 No branding leaks detected")
            lines.append("")
            lines.append("No vendor name, promo links or logo images remained after the rebrand.")
            lines.append("")
        lines.append("> Please test on staging before merging `testing` \u2192 `main` (which "
                     "reaches the live site). Upstream can change its own page slugs or "
                     "add features this script has not seen.")
    report = "\n".join(lines) + "\n"
    if path:
        open(path, "w", encoding="utf-8", newline="\n").write(report)
    log("")
    log(report)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".", help="path to the theme repo root")
    ap.add_argument("--zip", default=os.environ.get("WLCMS_ZIP"),
                    help="use this local plugin zip instead of downloading")
    ap.add_argument("--force", action="store_true",
                    help="apply even if upstream is not newer")
    args = ap.parse_args()

    repo = os.path.abspath(args.repo)
    report_path = os.environ.get("SYNC_REPORT_PATH") or os.path.join(tempfile.gettempdir(), "sync-report.md")

    current_wl = read_current_version(repo)
    log("Embedded White Label CMS version: %s" % current_wl)

    if args.zip:
        new_wl_hint = None
        zip_bytes = open(args.zip, "rb").read()
        log("Using local zip: %s" % args.zip)
    else:
        new_wl_hint, download_link = latest_upstream()
        log("Latest published version: %s" % new_wl_hint)
        if not args.force and version_key(new_wl_hint) <= version_key(current_wl):
            log("Already up to date \u2014 nothing to do.")
            set_output("updated", "false")
            write_report(report_path, False, current_wl, current_wl, None, None, [])
            return
        zip_bytes = download_zip(download_link)

    workdir = tempfile.mkdtemp(prefix="wlcms-")
    try:
        src = extract_plugin(zip_bytes, workdir)
        # Resolve the real version from the plugin header when we used a local zip.
        new_wl = new_wl_hint
        header = ""
        for cand in ("wlcms-plugin.php",):
            p = os.path.join(src, cand)
            if os.path.exists(p):
                header = open(p, "r", encoding="utf-8", errors="ignore").read()
        m = re.search(r"(?mi)^\s*\*?\s*Version:\s*([0-9][0-9A-Za-z.\-]*)", header)
        if m:
            new_wl = m.group(1)
        if not new_wl:
            new_wl = current_wl
        log("Applying rebrand for White Label CMS %s" % new_wl)

        dest = os.path.join(repo, "site-branding")
        warnings = apply_rebrand(src, dest)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    update_loader_version(repo, new_wl)
    theme_from, theme_to = bump_theme_version(repo)
    update_readme(repo, theme_to, new_wl)

    set_output("updated", "true")
    set_output("wlcms_version", new_wl)
    set_output("theme_version", theme_to)
    set_output("warnings", str(len(warnings)))
    write_report(report_path, True, current_wl, new_wl, theme_from, theme_to, warnings)
    log("Done. Rebrand applied; %d item(s) flagged for review." % len(warnings))


if __name__ == "__main__":
    main()
