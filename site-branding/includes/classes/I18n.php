<?php

/**
 * Define the internationalization functionality
 *
 * Loads and defines the internationalization files for this plugin
 * so that it is ready for translation.
 */

class WLCMS_I18n
{
    function __construct()
    {
        add_action('init', array($this, 'load_textdomain'));
    }

    public function load_textdomain()
    {

        $domain = 'white-label-cms';

        // Embedded in the theme: load the .mo straight from the theme's copy of
        // the language files instead of wp-content/languages/plugins/.
        if (defined('WLCMS_DIR')) {
            $locale = function_exists('determine_locale') ? determine_locale() : get_locale();
            $locale = apply_filters('plugin_locale', $locale, $domain);
            $mofile = WLCMS_DIR . 'languages/' . $domain . '-' . $locale . '.mo';

            if (file_exists($mofile)) {
                load_textdomain($domain, $mofile);
            }
            return;
        }

        // Fallback: behave like the original standalone plugin.
        $plugin_rel_path = $domain . '/languages/';
        load_plugin_textdomain(
            $domain,
            false,
            $plugin_rel_path
        );
    }
}

new WLCMS_I18n();
