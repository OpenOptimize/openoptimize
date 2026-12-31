<?php
if ( ! defined( 'WP_UNINSTALL_PLUGIN' ) ) {
	exit;
}
global $wpdb;
// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared -- The name of our own table.
$wpdb->query( "DROP TABLE IF EXISTS {$wpdb->prefix}openoptimize_crawlers" );
delete_option( 'openoptimize_crawlers_problem' );
