<?php
/**
 * Site Branding — built into the RMPIT child theme.
 *
 * Provides the admin / login branding and CMS-customisation features from the
 * theme itself, so there is no separate plugin to install or keep updated. The
 * engine lives in /site-branding and is bootstrapped here.
 *
 * Credit / licence: the branding engine is derived from White Label CMS 2.7.14
 * (www.videousermanuals.com), used under the GPL. This attribution is kept here
 * in source for licence compliance and is not shown anywhere in the admin UI.
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

/*
 * Bow out if the standalone White Label CMS plugin is ALSO active. Plugins load
 * before a theme's functions.php, so if the plugin already defined these
 * constants we let it own the feature and avoid a fatal "cannot redeclare" /
 * duplicate-class clash. (You can safely deactivate and delete that plugin now
 * that the theme provides the same thing.)
 */
if ( defined( 'WLCMS_VERSION' ) || class_exists( 'WLCMS_Loader' ) ) {
	return;
}

define( 'WLCMS_VERSION', '2.7.14' );
define( 'WLCMS_DIR', trailingslashit( get_stylesheet_directory() ) . 'site-branding/' );
define( 'WLCMS_ASSETS_URL', trailingslashit( get_stylesheet_directory_uri() ) . 'site-branding/assets/' );
define( 'WLCMS_BASENAME', 'site-branding/site-branding.php' );
define( 'WLCMS_ASSETS_DIR', WLCMS_DIR . 'assets/' );
define( 'WLCMS_SCREEN_ID', 'settings_page_wlcms-plugin' );

include_once WLCMS_DIR . 'includes/classes/I18n.php';
include_once WLCMS_DIR . 'includes/classes/Loader.php';
include_once WLCMS_DIR . 'includes/Functions.php';

global $wlcms;

if ( ! function_exists( 'wlcms' ) ) :
	function wlcms() {
		global $wlcms;

		$wlcms = WLCMS_Loader::getInstance();

		return $wlcms;
	}
endif;

wlcms();
