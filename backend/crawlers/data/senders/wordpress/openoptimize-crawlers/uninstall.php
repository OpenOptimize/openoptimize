<?php
if ( ! defined( 'WP_UNINSTALL_PLUGIN' ) ) {
	exit;
}
global $wpdb;
// phpcs:ignore WordPress.DB.PreparedSQL.InterpolatedNotPrepared -- The name of our own table.
$wpdb->query( "DROP TABLE IF EXISTS {$wpdb->base_prefix}openoptimize_crawlers" );
delete_site_option( 'openoptimize_crawlers_problem' );
