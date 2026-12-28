<?php
/**
 * Client Dashboard — bundled Elementor template.
 *
 * Registers the bundled Elementor export (/elementor-templates/client-dashboard.json)
 * into Elementor's template library so that "Client Dashboard" appears under
 * Add Template -> My Templates on every site running this theme. The client can
 * then insert it into any page and edit it like any other Elementor template.
 *
 * It is self-maintaining and idempotent:
 *   - creates the library template the first time (and if it is ever deleted),
 *   - refreshes it in place when the bundled JSON changes (tracked by a hash),
 *   - never touches pages the client built from it — only the library master.
 *
 * Requires Elementor with the Flexbox Container feature (standard on Elementor
 * 3.16+). It does nothing when Elementor is not active.
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

const RMPIT_CD_OPTION   = 'rmpit_client_dashboard_template';
const RMPIT_CD_TITLE    = 'Client Dashboard';
const RMPIT_CD_JSON_REL = '/elementor-templates/client-dashboard.json';

/**
 * Make sure the library template exists and is up to date. Cheap to call: it
 * reads one option and bails unless something actually needs writing.
 */
function rmpit_client_dashboard_sync() {
	// Elementor must be loaded (defines this constant) and its CPT registered.
	if ( ! defined( 'ELEMENTOR_VERSION' ) || ! post_type_exists( 'elementor_library' ) ) {
		return;
	}

	$file = get_stylesheet_directory() . RMPIT_CD_JSON_REL;
	if ( ! is_readable( $file ) ) {
		return;
	}

	$raw = file_get_contents( $file );
	if ( false === $raw || '' === $raw ) {
		return;
	}

	$hash  = md5( $raw );
	$state = get_option( RMPIT_CD_OPTION );
	$state = is_array( $state ) ? $state : array();
	$known_id   = isset( $state['id'] ) ? (int) $state['id'] : 0;
	$known_hash = isset( $state['hash'] ) ? $state['hash'] : '';

	// Already present, same content, post still there -> nothing to do.
	if ( $known_id && $known_hash === $hash && 'elementor_library' === get_post_type( $known_id ) ) {
		return;
	}

	$data = json_decode( $raw, true );
	if ( ! is_array( $data ) || empty( $data['content'] ) ) {
		return;
	}

	$type          = ! empty( $data['type'] ) ? sanitize_key( $data['type'] ) : 'page';
	$elementor_data = wp_slash( wp_json_encode( $data['content'] ) );

	// Reuse the existing master if it is still around, otherwise create one.
	$post_id = ( $known_id && 'elementor_library' === get_post_type( $known_id ) ) ? $known_id : 0;

	if ( ! $post_id ) {
		$post_id = wp_insert_post(
			array(
				'post_title'  => RMPIT_CD_TITLE,
				'post_status' => 'publish',
				'post_type'   => 'elementor_library',
			)
		);
		if ( is_wp_error( $post_id ) || ! $post_id ) {
			return;
		}
	}

	// Classify it so it shows in the right place in the library.
	wp_set_object_terms( $post_id, $type, 'elementor_library_type' );
	update_post_meta( $post_id, '_elementor_template_type', $type );
	update_post_meta( $post_id, '_elementor_edit_mode', 'builder' );
	update_post_meta( $post_id, '_elementor_data', $elementor_data );
	update_post_meta( $post_id, '_elementor_version', ELEMENTOR_VERSION );

	if ( ! empty( $data['page_settings'] ) && is_array( $data['page_settings'] ) ) {
		update_post_meta( $post_id, '_elementor_page_settings', $data['page_settings'] );
	}

	// Drop any cached CSS so Elementor regenerates it from the fresh data.
	delete_post_meta( $post_id, '_elementor_css' );

	update_option(
		RMPIT_CD_OPTION,
		array(
			'id'      => (int) $post_id,
			'hash'    => $hash,
			'version' => isset( $data['version'] ) ? (string) $data['version'] : '',
		),
		false
	);
}

// Keep it current from the admin side (where the library lives).
add_action( 'admin_init', 'rmpit_client_dashboard_sync' );

// Also run once right after the theme is switched on, so it is ready immediately.
add_action( 'after_switch_theme', 'rmpit_client_dashboard_sync' );
