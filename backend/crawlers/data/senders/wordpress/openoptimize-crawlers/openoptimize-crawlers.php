<?php
/**
 * Plugin Name:       OpenOptimize Crawlers
 * Description:       Tells OpenOptimize which search engines and AI tools ask this site for its pages. Visits by people are never noted.
 * Version:           1.0.0
 * Requires at least: 5.8
 * Requires PHP:      7.4
 * License:           MIT
 * License URI:       https://opensource.org/license/mit
 *
 * A crawler's request is noted once its page has gone out, in one small row. A task in the background
 * sends the rows each minute and deletes them once they have been taken, so no visitor waits for it.
 *
 * A page that a cache gives out never reaches WordPress, so this can't see it.
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

require_once __DIR__ . '/details.php';

const OPENOPTIMIZE_CRAWLERS_TASK  = 'openoptimize_crawlers_send';
const OPENOPTIMIZE_CRAWLERS_MOST  = 1000;
const OPENOPTIMIZE_CRAWLERS_KEEP  = 20000;

function openoptimize_crawlers_table() {
	global $wpdb;
	return $wpdb->prefix . 'openoptimize_crawlers';
}

function openoptimize_crawlers_is_crawler( $agent ) {
	if ( preg_match( OPENOPTIMIZE_CRAWLERS_NAMED, $agent ) ) {
		return true;
	}
	$said = preg_replace( '/(?<![a-z0-9])cubot(?![a-z0-9])/i', '', $agent );
	return 1 === preg_match( '/(?:bot|crawler|spider)(?![a-z])/i', (string) $said );
}

function openoptimize_crawlers_address() {
	// Behind a proxy REMOTE_ADDR is the proxy's. Name the header it puts the visitor's address in, in wp-config.php:
	// define( 'OPENOPTIMIZE_CRAWLERS_IP_HEADER', 'HTTP_CF_CONNECTING_IP' );
	$from = defined( 'OPENOPTIMIZE_CRAWLERS_IP_HEADER' ) ? OPENOPTIMIZE_CRAWLERS_IP_HEADER : 'REMOTE_ADDR';
	$said = isset( $_SERVER[ $from ] ) ? explode( ',', (string) wp_unslash( $_SERVER[ $from ] ) ) : array( '' );
	return (string) filter_var( trim( $said[0] ), FILTER_VALIDATE_IP );
}

function openoptimize_crawlers_note() {
	global $wpdb;
	$agent = isset( $_SERVER['HTTP_USER_AGENT'] ) ? (string) wp_unslash( $_SERVER['HTTP_USER_AGENT'] ) : '';
	$path  = isset( $_SERVER['REQUEST_URI'] ) ? (string) wp_unslash( $_SERVER['REQUEST_URI'] ) : '';
	if ( '' === $agent || '' === $path || 'cli' === PHP_SAPI || ! openoptimize_crawlers_is_crawler( $agent ) ) {
		return;
	}
	// Let the page go first, where the server can.
	if ( function_exists( 'fastcgi_finish_request' ) ) {
		fastcgi_finish_request();
	} elseif ( function_exists( 'litespeed_finish_request' ) ) {
		litespeed_finish_request();
	}
	$line = wp_json_encode(
		array(
			'id'         => wp_generate_uuid4(),
			'time'       => gmdate( 'Y-m-d\TH:i:s\Z', (int) ( isset( $_SERVER['REQUEST_TIME'] ) ? $_SERVER['REQUEST_TIME'] : time() ) ),
			'host'       => isset( $_SERVER['HTTP_HOST'] ) ? (string) wp_unslash( $_SERVER['HTTP_HOST'] ) : '',
			'path'       => $path,
			'status'     => (int) http_response_code(),
			'user_agent' => $agent,
			'ip'         => openoptimize_crawlers_address(),
		),
		JSON_INVALID_UTF8_SUBSTITUTE
	);
	if ( ! $line || strlen( $line ) > 32000 ) {
		return;
	}
	$wpdb->insert( openoptimize_crawlers_table(), array( 'line' => $line ), array( '%s' ) );
	if ( ! wp_next_scheduled( OPENOPTIMIZE_CRAWLERS_TASK ) ) {
		wp_schedule_single_event( time() + 60, OPENOPTIMIZE_CRAWLERS_TASK );
	}
}
add_action( 'shutdown', 'openoptimize_crawlers_note', PHP_INT_MAX );

function openoptimize_crawlers_send() {
	global $wpdb;
	$table = openoptimize_crawlers_table();
	// phpcs:disable WordPress.DB.PreparedSQL.InterpolatedNotPrepared -- The name of our own table.
	for ( $turn = 0; $turn < 20; $turn++ ) {
		$rows = $wpdb->get_results( $wpdb->prepare( "SELECT id, line FROM {$table} ORDER BY id LIMIT %d", OPENOPTIMIZE_CRAWLERS_MOST ) );
		if ( ! $rows ) {
			return;
		}
		$answer = wp_remote_post(
			OPENOPTIMIZE_CRAWLERS_ADDRESS,
			array(
				'timeout' => 30,
				'headers' => array(
					'Authorization' => 'Bearer ' . OPENOPTIMIZE_CRAWLERS_SECRET,
					'Content-Type'  => 'application/x-ndjson',
				),
				'body'    => implode( "\n", wp_list_pluck( $rows, 'line' ) ) . "\n",
			)
		);
		$status = (int) wp_remote_retrieve_response_code( $answer );
		if ( 200 !== $status ) {
			update_option( 'openoptimize_crawlers_problem', is_wp_error( $answer ) ? $answer->get_error_message() : 'OpenOptimize answered ' . $status, false );
			// Kept for later, but never without end: the oldest go first.
			$last = (int) $wpdb->get_var( "SELECT MAX(id) FROM {$table}" );
			$wpdb->query( $wpdb->prepare( "DELETE FROM {$table} WHERE id <= %d", $last - OPENOPTIMIZE_CRAWLERS_KEEP ) );
			wp_schedule_single_event( time() + 300, OPENOPTIMIZE_CRAWLERS_TASK );
			return;
		}
		delete_option( 'openoptimize_crawlers_problem' );
		// By their own numbers: one still being written can have a lower number than the last of these.
		$ids = implode( ',', array_map( 'intval', wp_list_pluck( $rows, 'id' ) ) );
		$wpdb->query( "DELETE FROM {$table} WHERE id IN ({$ids})" );
	}
	wp_schedule_single_event( time() + 60, OPENOPTIMIZE_CRAWLERS_TASK );
	// phpcs:enable
}
add_action( OPENOPTIMIZE_CRAWLERS_TASK, 'openoptimize_crawlers_send' );

function openoptimize_crawlers_start() {
	global $wpdb;
	require_once ABSPATH . 'wp-admin/includes/upgrade.php';
	$table = openoptimize_crawlers_table();
	dbDelta( "CREATE TABLE {$table} (\n  id bigint(20) unsigned NOT NULL AUTO_INCREMENT,\n  line mediumtext NOT NULL,\n  PRIMARY KEY  (id)\n) {$wpdb->get_charset_collate()};" );
}
register_activation_hook( __FILE__, 'openoptimize_crawlers_start' );

function openoptimize_crawlers_stop() {
	wp_clear_scheduled_hook( OPENOPTIMIZE_CRAWLERS_TASK );
}
register_deactivation_hook( __FILE__, 'openoptimize_crawlers_stop' );

function openoptimize_crawlers_problem() {
	$problem = get_option( 'openoptimize_crawlers_problem' );
	if ( $problem && current_user_can( 'manage_options' ) ) {
		printf( '<div class="notice notice-warning"><p>%s</p></div>', esc_html( 'OpenOptimize Crawlers can’t send what it noted, and tries again every five minutes. ' . $problem . '.' ) );
	}
}
add_action( 'admin_notices', 'openoptimize_crawlers_problem' );
