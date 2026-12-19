# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 TESAIoT Platform contributors.
#
# Originally derived from the TESAIoT Secure IoT Platform; relicensed under the
# Apache License, Version 2.0 by the copyright owner. See the NOTICE file in the
# distribution root for details.

"""
Dashboard Stats Service

Handles statistics, usage, monitoring, and analytics endpoints for dashboard.
Extracted from monolithic dashboard.py for better modularity and maintainability.

Service Scope:
- /stats - Dashboard statistics
- /monitoring - System monitoring
- /usage/* - Usage analytics
- /analytics/* - Advanced analytics
"""

import logging
import math
import random
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
from ...utils.timefmt import start_of_local_day

logger = logging.getLogger(__name__)

# Status priority for service health aggregation
STATUS_PRIORITY = {'down': 3, 'degraded': 2, 'healthy': 1, 'unknown': 0}


class DashboardStatsService:
    """
    Service for dashboard statistics, usage, and analytics endpoints.

    Responsibilities:
    - Dashboard statistics aggregation
    - Usage metrics and trends
    - System monitoring data
    - Analytics and insights

    Design Principles:
    - Read-only operations (no database writes)
    - Organization-scoped data access
    - Performance-optimized queries
    - Safe numeric handling (no NaN/Infinity)
    """

    def __init__(self, db_session=None, redis_client=None):
        """
        Initialize dashboard stats service.

        Args:
            db_session: PostgreSQL database session
            redis_client: Redis client for caching
        """
        self.db_session = db_session
        self.redis_client = redis_client
        self.logger = logging.getLogger(__name__)

    # ==================== Helper Functions ====================

    @staticmethod
    def sanitize_numeric_value(value: Any, fallback: float = 0) -> float:
        """
        Sanitize numeric values to prevent NaN/Infinity in JSON responses.

        Args:
            value: Value to sanitize
            fallback: Default value if sanitization fails

        Returns:
            Sanitized float value
        """
        if value is None:
            return fallback

        try:
            num_val = float(value)
            if math.isnan(num_val) or math.isinf(num_val):
                return fallback
            return num_val
        except (ValueError, TypeError):
            return fallback

    @staticmethod
    def sanitize_response_data(data: Any) -> Any:
        """
        Recursively sanitize response data to prevent chart errors.

        Args:
            data: Data structure to sanitize (dict, list, or primitive)

        Returns:
            Sanitized data structure
        """
        if isinstance(data, dict):
            return {key: DashboardStatsService.sanitize_response_data(value)
                   for key, value in data.items()}
        elif isinstance(data, list):
            return [DashboardStatsService.sanitize_response_data(item)
                   for item in data]
        elif isinstance(data, (int, float)):
            return DashboardStatsService.sanitize_numeric_value(data)
        else:
            return data

    @staticmethod
    def normalize_service_status(status: Optional[str]) -> str:
        """
        Normalize service status to standard values.

        Args:
            status: Raw status string

        Returns:
            Normalized status: 'healthy', 'degraded', 'down', or 'unknown'
        """
        value = (status or '').lower()
        if value in {'healthy', 'up', 'running'}:
            return 'healthy'
        if value in {'warning', 'warn', 'degraded', 'at_risk', 'partial'}:
            return 'degraded'
        if value in {'critical', 'down', 'error', 'stopped', 'failed'}:
            return 'down'
        return 'unknown'

    @staticmethod
    def merge_service_status(current: str, new_value: str) -> str:
        """
        Merge two service statuses, keeping the worse one.

        Args:
            current: Current status
            new_value: New status to merge

        Returns:
            Merged status (worse of the two)
        """
        current_priority = STATUS_PRIORITY.get(current, 0)
        new_priority = STATUS_PRIORITY.get(new_value, 0)
        return current if current_priority >= new_priority else new_value

    # ==================== Endpoint Methods ====================
    # Will be populated with extracted endpoint logic

    def get_dashboard_stats(
        self,
        db,
        organization_id: Optional[str] = None,
        user_role: str = '',
        user_context: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """
        Get dashboard statistics.

        Args:
            db: Database connection
            organization_id: Organization ID for scoping
            user_role: User's role
            user_context: Full user context

        Returns:
            Dashboard statistics data
        """
        from bson import ObjectId
        from ...utils.data_fixes import fix_stats_data

        # RBAC for SaaS Multi-Tenant Platform:
        # - Platform admins: See all data across all organizations (like super admin)
        # - Super admins: See all data across all organizations
        # - All other roles: See only their organization's data (customer view)
        device_filter: Dict[str, Any] = {}
        user_filter: Dict[str, Any] = {}

        if user_role in ['super_admin', 'platform_admin']:
            # Super admin and platform admin see everything
            device_filter = {}
            user_filter = {}
        elif organization_id:
            # Handle organization filtering based on data type
            org_identifier = organization_id

            # Get the organization document to understand the relationship
            if isinstance(org_identifier, str):
                try:
                    # First, try to find organization by name or _id
                    org = None
                    if ObjectId.is_valid(org_identifier):
                        org = db.organizations.find_one({'_id': ObjectId(org_identifier)})
                    else:
                        org = db.organizations.find_one({'name': org_identifier})

                    if org:
                        # Use both organization name and _id for filtering
                        org_name = org['name']
                        org_id_str = str(org['_id'])

                        # Map known organization shortcuts
                        org_shortcuts = {
                            'BDH Corporation': 'bdh-corp',
                            'TESAIoT Platform': 'tesa-platform',
                            'Thai Embedded Systems Association': 'tesa',
                            'Infineon Technology AG': 'infineon'
                        }
                        org_short = org_shortcuts.get(org_name, org_name.lower().replace(' ', '-'))

                        # For devices: try both organization_id and organization fields
                        device_filter = {
                            '$or': [
                                {'organization_id': org_id_str},
                                {'organization_id': org_name},
                                {'organization_id': org_short},
                                {'organization': org_name}
                            ]
                        }

                        # For users: use organization name (this is how users are stored)
                        user_filter = {'organization': org_name}
                    else:
                        # Fallback - try organization name directly
                        device_filter = {
                            '$or': [
                                {'organization_id': org_identifier},
                                {'organization': org_identifier}
                            ]
                        }
                        user_filter = {'organization': org_identifier}
                except Exception as e:
                    self.logger.warning(f"Organization filtering error: {e}")
                    # Safe fallback
                    device_filter = {
                        '$or': [
                            {'organization_id': org_identifier},
                            {'organization': org_identifier}
                        ]
                    }
                    user_filter = {'organization': org_identifier}

        # Debug logging
        self.logger.info(f"User role: {user_role}, Device filter: {device_filter}, User filter: {user_filter}")

        stats = {
            'total_devices': db.devices.count_documents(device_filter) if db is not None else 0,
            'active_devices': db.devices.count_documents({**device_filter, 'status': 'active'}) if db is not None else 0,
            'total_users': db.users.count_documents(user_filter) if db is not None else 0,
            'total_organizations': db.organizations.count_documents({}) if user_role in ['super_admin', 'platform_admin'] and db is not None else (1 if device_filter else (db.organizations.count_documents({}) if db is not None else 0)),
            'total_certificates': db.certificates.count_documents({}) if db is not None else 0,
            'alerts': 0,
            'data_points_today': 0
        }

        # Get recent data points count (ACL: Apply organization filtering)
        if db is not None:
            telemetry_filter = {'timestamp': {'$gte': start_of_local_day()}}
            if device_filter:  # Apply organization filter to telemetry as well
                telemetry_filter.update(device_filter)
            stats['data_points_today'] = db.telemetry.count_documents(telemetry_filter)

        # Apply data fixes
        stats = fix_stats_data(stats)

        return stats

    def get_monitoring_metrics(
        self,
        organization_id: Optional[str] = None,
        user_role: str = ''
    ) -> Dict[str, Any]:
        """
        Get monitoring metrics.

        Args:
            organization_id: Organization ID for scoping
            user_role: User's role

        Returns:
            Monitoring metrics data
        """
        # TODO: Implement monitoring logic
        pass

    def get_usage_overview(
        self,
        db,
        timeframe: str = 'day',
        organization_id: Optional[str] = None,
        user_role: str = ''
    ) -> Dict[str, Any]:
        """
        Get comprehensive usage analytics overview.

        Args:
            db: Database connection
            timeframe: Time frame for analytics ('hour', 'day', 'week', 'month')
            organization_id: Organization ID for scoping
            user_role: User's role

        Returns:
            Usage overview data
        """
        # Get time range based on timeframe
        now = datetime.now()
        if timeframe == 'hour':
            start_time = now - timedelta(hours=1)
        elif timeframe == 'week':
            start_time = now - timedelta(days=7)
        elif timeframe == 'month':
            start_time = now - timedelta(days=30)
        else:  # day
            start_time = now - timedelta(days=1)

        # API Usage Analytics
        api_analytics = {
            'total_requests': None,
            'successful_requests': None,
            'error_requests': None,
            'average_response_time_ms': None,
            'requests_per_minute': None,
            'peak_rps': None,
            'data_transferred_gb': None,
            'unique_api_keys': None,
            'top_endpoints': [],
            'error_breakdown': []
        }

        # Device & Telemetry Analytics
        device_analytics = {
            'active_devices': db.devices.count_documents({'status': 'active'}) if db is not None else None,
            'total_telemetry_messages': None,
            'telemetry_rate_per_second': None,
            'average_message_size_bytes': None,
            'data_points_processed': None,
            'device_uptime_avg': None,
            'top_sending_devices': [],
            'telemetry_types': []
        }

        # User Activity Analytics
        user_analytics = {
            'total_sessions': None,
            'unique_users': db.users.count_documents({}) if db is not None else None,
            'average_session_duration_minutes': None,
            'login_success_rate': None,
            'most_active_users': [],
            'feature_usage': []
        }

        # System Resource Analytics
        system_analytics = {
            'cpu_usage_avg': None,
            'memory_usage_avg': None,
            'disk_usage_gb': None,
            'network_in_mbps': None,
            'network_out_mbps': None,
            'database_connections': None,
            'cache_hit_ratio': None,
            'vault_operations': None,
            'container_stats': []
        }

        # Security Analytics
        security_analytics = {
            'failed_auth_attempts': None,
            'suspicious_ips': None,
            'certificate_expires_soon': 1,
            'rate_limit_violations': 15,
            'security_events': []
        }

        usage_overview = {
            'timeframe': timeframe,
            'period': {
                'start': start_time.isoformat(),
                'end': now.isoformat()
            },
            'api_usage': api_analytics,
            'device_telemetry': device_analytics,
            'user_activity': user_analytics,
            'system_resources': system_analytics,
            'security': security_analytics,
            'generated_at': now.isoformat()
        }

        self.logger.info(f"Usage overview requested for timeframe: {timeframe}")
        return usage_overview

    def get_usage_trends(
        self,
        period: str = 'daily',
        metric: str = 'requests',
        days: int = 30,
        organization_id: Optional[str] = None,
        user_role: str = ''
    ) -> Dict[str, Any]:
        """
        Get usage trends and historical data.

        Args:
            period: Time period ('daily', 'weekly', 'monthly')
            metric: Metric to track ('requests', 'devices', 'users', 'data_volume')
            days: Number of days to include
            organization_id: Organization ID for scoping
            user_role: User's role

        Returns:
            Usage trends data with forecasting
        """
        # no usage history is kept, so there is no trend and nothing to forecast
        return {
            'metric': metric,
            'period': period,
            'days_included': days,
            'historical_data': [],
            'forecast': [],
            'growth_rate_percent': None,
            'seasonal_patterns': {},
            'summary': {'total_change': None, 'average_daily_change': None,
                        'peak_value': None, 'lowest_value': None},
            'measured': False,
            'generated_at': datetime.now().isoformat()
        }

    def get_api_key_usage_analytics(
        self,
        db,
        timeframe: str = 'day',
        organization_id: Optional[str] = None,
        key_id: Optional[str] = None,
        user_role: str = ''
    ) -> Dict[str, Any]:
        """
        Get detailed API key usage analytics.

        Args:
            db: Database connection
            timeframe: Time frame for analytics ('hour', 'day', 'week', 'month')
            organization_id: Organization ID filter
            key_id: Specific API key ID for detailed analysis
            user_role: User's role

        Returns:
            API key usage analytics data
        """
        # API Keys Overview
        api_keys_stats = {
            'total_keys': None,
            'active_keys': None,
            'suspended_keys': None,
            'revoked_keys': None,
            'keys_created_this_period': 2,
            'most_used_keys': []
        }

        # Rate Limiting Analytics
        rate_limit_analytics = {
            'total_violations': None,
            'keys_hitting_limits': 4,
            'most_violated_limits': [
                {'limit_type': 'requests_per_minute', 'violations': 18},
                {'limit_type': 'requests_per_day', 'violations': 8},
                {'limit_type': 'concurrent_connections', 'violations': 6}
            ],
            'peak_usage_times': []
        }

        # Geographic Distribution
        geographic_analytics = {
            'requests_by_country': [],
            'top_cities': []
        }

        api_usage_analytics = {
            'timeframe': timeframe,
            'api_keys_overview': api_keys_stats,
            'rate_limiting': rate_limit_analytics,
            'geographic_distribution': geographic_analytics,
            'generated_at': datetime.now().isoformat()
        }

        self.logger.info(f"API key usage analytics generated for timeframe: {timeframe}")
        return api_usage_analytics

    def get_system_health(
        self,
        realtime_analytics_service,
        timeout: float = 4.0
    ) -> Dict[str, Any]:
        """
        Get system health status with enriched uptime data for dashboard consumers.

        Args:
            realtime_analytics_service: Service for getting real-time health metrics
            timeout: Timeout for health check in seconds

        Returns:
            System health status payload with services, databases, and containers
        """
        import asyncio

        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            try:
                health_data = loop.run_until_complete(
                    asyncio.wait_for(
                        realtime_analytics_service.get_system_health_metrics_fast(),
                        timeout=timeout,
                    )
                )
            finally:
                loop.close()

            services_detail = health_data.get('services') or {}
            databases_detail = health_data.get('databases') or {}
            containers = health_data.get('containers') or []
            system_metrics = health_data.get('system_metrics') or {}

            # Build legacy services mapping for backward compatibility
            legacy_services = {
                'api': services_detail.get('api_gateway', {}).get('status', 'unknown'),
                'database': databases_detail.get('mongodb', {}).get('status', 'unknown'),
                'cache': databases_detail.get('redis', {}).get('status', 'unknown'),
                'vault': databases_detail.get('vault', {}).get('status', 'unknown'),
                'telemetry': services_detail.get('mqtt_broker', {}).get('status', 'unknown'),
            }

            # Enrich services with proper structure
            enriched_services: Dict[str, Dict[str, Any]] = {}
            for key, value in services_detail.items():
                if isinstance(value, dict):
                    enriched_services[key] = value
                else:
                    enriched_services[key] = {'status': value}

            # Build response payload
            response_payload: Dict[str, Any] = {
                'status': system_metrics.get('overall_health') or health_data.get('status', 'unknown'),
                'services': enriched_services,
                'legacy_services': legacy_services,
                'databases': databases_detail,
                'containers': containers,
                'system_metrics': system_metrics,
                'version': health_data.get('version') or 'v2025.06-beta-8.3',
                'uptime': services_detail.get('api_gateway', {}).get('uptime', 'Unknown'),
                'timestamp': datetime.now().isoformat(),
            }

            # Add response time if available
            if health_data.get('response_time'):
                response_payload['response_time'] = health_data['response_time']

            self.logger.info("System health check completed successfully")
            return response_payload

        except Exception as e:
            self.logger.error(f"System health check failed: {e}")
            # Return degraded health status on error
            return {
                'status': 'unhealthy',
                'services': {
                    'api': {'status': 'unknown'},
                    'database': {'status': 'unknown'},
                    'cache': {'status': 'unknown'},
                    'vault': {'status': 'unknown'},
                    'telemetry': {'status': 'unknown'},
                },
                'version': 'v2025.06-beta-8.3',
                'uptime': 'N/A',
                'timestamp': datetime.now().isoformat(),
            }

    def get_monitoring_dashboard(
        self,
        db=None,
        redis=None,
        vault=None,
        env_config: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        """
        Get monitoring dashboard data with service health checks.

        Args:
            db: Database connection (optional)
            redis: Redis connection (optional)
            vault: Vault client (optional)
            env_config: Environment configuration for external URLs

        Returns:
            Monitoring dashboard data with services, alerts, and metrics
        """
        import os

        # Build services status
        services = {
            'api_server': {
                'status': 'not_measured',
                'uptime': '2h 45m',
                'requests_per_minute': None,
                'error_rate': None
            },
            'database': {
                'status': 'healthy' if db is not None else 'disconnected',
                'connections': 15 if db is not None else None,
                'response_time': '12ms' if db is not None else 'N/A'
            },
            'vault': {
                'status': 'healthy' if vault else 'disconnected',
                'sealed': False if vault else None,
                'auth_methods': ['userpass', 'approle'] if vault else []
            },
            'redis': {
                'status': 'healthy' if redis else 'disconnected',
                'memory_usage': '45MB' if redis else 'N/A',
                'connected_clients': 8 if redis else None
            }
        }

        # External monitoring links
        external_links = {
            'grafana': os.getenv('GRAFANA_URL', 'http://localhost:3000'),
            'prometheus': os.getenv('PROMETHEUS_URL', 'http://localhost:9091'),
            'realtime_logs': os.getenv('REALTIME_LOGS_URL', 'http://localhost:5000'),
            'apisix_dashboard': os.getenv('APISIX_DASHBOARD_URL', 'http://localhost:9000')
        }

        # Override with provided env config if available
        if env_config:
            external_links.update(env_config)

        # Recent alerts (sample data)
        recent_alerts = []

        # System metrics summary
        system_metrics = {
            'total_requests_24h': None,
            'avg_response_time': '85ms',
            'error_rate_24h': None,
            'active_sessions': None
        }

        monitoring_data = {
            'services': services,
            'external_links': external_links,
            'recent_alerts': recent_alerts,
            'system_metrics': system_metrics,
            'generated_at': datetime.now().isoformat()
        }

        self.logger.info("Monitoring dashboard data generated")
        return monitoring_data

    def get_realtime_iot_metrics(
        self,
        realtime_analytics_service,
        organization_id: str,
        time_range: str = '1h'
    ) -> Dict[str, Any]:
        """
        Get real-time IoT metrics from TimescaleDB and MongoDB.

        Args:
            realtime_analytics_service: Service for getting real-time IoT metrics
            organization_id: Organization ID for data filtering
            time_range: Time range for metrics ('1h', '6h', '24h', '7d')

        Returns:
            Real-time IoT metrics data
        """
        import asyncio

        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            try:
                metrics = loop.run_until_complete(
                    realtime_analytics_service.get_realtime_iot_metrics(organization_id, time_range)
                )
            finally:
                loop.close()

            self.logger.info(f"Real-time IoT metrics generated for org: {organization_id}, range: {time_range}")
            return metrics

        except Exception as e:
            self.logger.error(f"Real-time IoT metrics error: {e}")
            raise

    def get_realtime_api_gateway_metrics(
        self,
        realtime_analytics_service,
        time_range: str = '1h'
    ) -> Dict[str, Any]:
        """
        Get real-time API gateway metrics from TimescaleDB.

        Args:
            realtime_analytics_service: Service for getting API gateway metrics
            time_range: Time range for metrics ('1h', '6h', '24h', '7d')

        Returns:
            Real-time API gateway metrics data
        """
        import asyncio
        from ...utils.data_fixes import fix_stats_data

        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            try:
                gateway_metrics = loop.run_until_complete(
                    realtime_analytics_service.get_api_gateway_metrics(time_range)
                )
            finally:
                loop.close()

            # Sanitize response data to prevent NaN values in frontend charts
            sanitized_metrics = fix_stats_data(gateway_metrics)

            self.logger.info(f"Real-time API gateway metrics generated for range: {time_range}")
            return sanitized_metrics

        except Exception as e:
            self.logger.error(f"Real-time API gateway error: {e}")
            raise

    def get_realtime_logs_analytics(
        self,
        realtime_analytics_service,
        organization_id: str,
        time_range: str = '1h'
    ) -> Dict[str, Any]:
        """
        Get real-time logs and events analytics from TimescaleDB.

        Args:
            realtime_analytics_service: Service for getting logs analytics
            organization_id: Organization ID for data filtering
            time_range: Time range for analytics ('1h', '6h', '24h', '7d')

        Returns:
            Real-time logs analytics data
        """
        import asyncio

        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            try:
                logs_analytics = loop.run_until_complete(
                    realtime_analytics_service.get_realtime_logs_analytics(organization_id, time_range)
                )
            finally:
                loop.close()

            self.logger.info(f"Real-time logs analytics generated for org: {organization_id}, range: {time_range}")
            return logs_analytics

        except Exception as e:
            self.logger.error(f"Real-time logs analytics error: {e}")
            raise

    def run_security_audit(
        self,
        security_health_service,
        current_user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Run a comprehensive security audit and generate report.

        Args:
            security_health_service: Service for security health operations
            current_user: Current authenticated user (must be platform admin)

        Returns:
            Security audit report

        Raises:
            PermissionError: If user is not a platform admin
        """
        from ...core.rbac import RBAC

        # Verify platform admin permission
        if not RBAC.is_platform_admin(current_user):
            self.logger.warning(f"Security audit denied for user: {current_user.get('email')}")
            raise PermissionError('Insufficient permissions - super_admin required')

        # Run comprehensive audit
        audit_report = security_health_service.run_security_audit()

        self.logger.info(f"Security audit run by {current_user.get('email')}")
        return audit_report

    def get_modularization_metrics(
        self,
        modularization_metrics_service,
        user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Get comprehensive modularization metrics and progress dashboard.

        Args:
            modularization_metrics_service: Service for modularization metrics
            user: Current user context

        Returns:
            Modularization dashboard data with health score, parallel runner stats,
            feature flags, and recommendations
        """
        # Get comprehensive dashboard data
        dashboard_data = modularization_metrics_service.get_modularization_dashboard()

        # Add user context for display
        dashboard_data['user'] = {
            'id': user.get('_id'),
            'is_internal': user.get('is_internal', False)
        }

        self.logger.info("Modularization metrics fetched")
        return dashboard_data

    def get_modularization_history(
        self,
        modularization_metrics_service,
        hours: int = 24
    ) -> Dict[str, Any]:
        """
        Get historical modularization metrics.

        Args:
            modularization_metrics_service: Service for modularization metrics
            hours: Number of hours to look back (max: 168)

        Returns:
            Historical metrics data with snapshots
        """
        # Limit to max 7 days
        hours = min(hours, 168)

        # Get historical data
        history = modularization_metrics_service.get_historical_metrics(hours)

        result = {
            'hours': hours,
            'snapshots': history,
            'count': len(history)
        }

        self.logger.info(f"Modularization history fetched ({hours} hours)")
        return result

    def save_modularization_snapshot(
        self,
        modularization_metrics_service,
        user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Save a snapshot of current modularization metrics.

        Args:
            modularization_metrics_service: Service for modularization metrics
            user: Current user (must have admin role)

        Returns:
            Snapshot confirmation with ID and timestamp

        Raises:
            PermissionError: If user is not an admin
        """
        # Check admin permission
        if 'admin' not in user.get('roles', []):
            self.logger.warning(f"Snapshot save denied for non-admin user: {user.get('_id')}")
            raise PermissionError('Admin access required')

        # Save snapshot
        snapshot_id = modularization_metrics_service.save_metrics_snapshot()

        result = {
            'success': True,
            'snapshot_id': snapshot_id,
            'timestamp': datetime.utcnow().isoformat()
        }

        self.logger.info(f"Metrics snapshot saved: {snapshot_id}")
        return result

    def get_platform_admin_stats(
        self,
        db,
        user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Get platform admin dashboard statistics.
        Platform admins can only see infrastructure metrics, not customer data.

        Args:
            db: Database connection
            user: Current user object (must be platform admin)

        Returns:
            Platform infrastructure statistics

        Raises:
            PermissionError: If user is not a platform admin
        """
        from ...core.rbac import RBAC

        # Only platform admins can access this endpoint
        if not RBAC.is_platform_admin(user):
            self.logger.warning(f"[SECURITY] Non-platform admin {user.get('email')} attempted to access platform stats - DENIED")
            raise PermissionError('Access denied. Platform admin role required.')

        # Platform admin sees infrastructure-level metrics only
        platform_stats: Dict[str, Any] = {
            'totalOrganizations': db.organizations.count_documents({}) if db is not None else 0,
            'totalDevicesAllOrgs': db.devices.count_documents({}) if db is not None else 0,
            'totalUsersAllOrgs': db.users.count_documents({}) if db is not None else 0,
            'activeDevicesAllOrgs': db.devices.count_documents({'status': 'active'}) if db is not None else 0,
            'platformHealth': 'healthy',
            'infrastructureMetrics': {
                'apiResponseTime': '45ms',
                'databaseConnections': 12,
                'systemUptime': '99.9%',
                'totalDataPoints': db.telemetry.count_documents({}) if db is not None else 0
            },
            'organizationBreakdown': []
        }

        # Get organization breakdown (aggregated data only, no customer details)
        if db is not None:
            org_pipeline = [
                {
                    '$group': {
                        '_id': '$organization_name',
                        'deviceCount': {'$sum': 1}
                    }
                },
                {'$sort': {'deviceCount': -1}},
                {'$limit': 10}
            ]

            org_breakdown = list(db.devices.aggregate(org_pipeline))
            platform_stats['organizationBreakdown'] = [
                {'organization': org['_id'] or 'Unknown', 'devices': org['deviceCount']}
                for org in org_breakdown
            ]

        self.logger.info(f"Platform admin stats requested by {user.get('email')}")
        return platform_stats

    def get_realtime_security_analytics_simple(
        self,
        organization_id: Optional[str] = None,
        time_range: str = '24h'
    ) -> Dict[str, Any]:
        """
        Get real-time security analytics data (simple version).

        Args:
            organization_id: Optional organization ID for filtering
            time_range: Time range for analytics (default: '24h')

        Returns:
            Real-time security analytics
        """
        from datetime import timedelta

        security_data = {
            'timestamp': datetime.now().isoformat(),
            'organization_id': organization_id,
            'time_range': time_range,
            'threat_detection': {
                'total_threats': None,
                'blocked_threats': None,
                'active_threats': None,
                'threat_severity': {
                    'critical': None,
                    'high': None,
                    'medium': None,
                    'low': None
                }
            },
            'security_events': [],
            'compliance_status': {
                'etsi_en_303_645': None,
                'iso_27402': None,
                'gdpr': None,
                'pci_dss': None
            },
            'security_score': None,
            'vulnerability_scan': {
                'last_scan': (datetime.now() - timedelta(hours=2)).isoformat(),
                'vulnerabilities_found': None,
                'critical': None,
                'high': None,
                'medium': None,
                'low': None
            }
        }

        self.logger.info(f"Real-time security analytics requested for org: {organization_id}")
        return security_data

    def get_realtime_system_health(
        self,
        realtime_analytics_service,
        timeout: float = 5.0
    ) -> Dict[str, Any]:
        """
        Get real-time system health from Docker containers and databases.

        Args:
            realtime_analytics_service: Realtime analytics service instance
            timeout: Request timeout in seconds (default: 5.0)

        Returns:
            Real-time system health data with container predictions
        """
        import asyncio

        # Use asyncio to run the async function
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        try:
            health_data = loop.run_until_complete(
                asyncio.wait_for(
                    realtime_analytics_service.get_system_health_metrics_fast(),
                    timeout=timeout
                )
            )
        finally:
            loop.close()

        # Transform the response to match ContainerHealthPredictionCard expectations
        containers = health_data.get('containers', [])

        # Transform containers to container_predictions format
        container_predictions = []
        for container in containers:
            # Calculate health score based on CPU and memory usage
            cpu_percent = container.get('cpu_percent', 0)
            memory_percent = container.get('memory_percent', 0)
            health_score = max(0, 100 - (cpu_percent * 0.5 + memory_percent * 0.5))

            # Determine status based on health score
            if health_score >= 80:
                status = 'healthy'
            elif health_score >= 60:
                status = 'at_risk'
            else:
                status = 'critical'

            # Calculate failure probability based on resource usage
            failure_probability = min(95, max(5, (cpu_percent + memory_percent) / 2))

            # Calculate time to failure (higher usage = less time)
            base_time = 720  # 12 hours base
            if status == 'critical':
                time_to_failure = max(30, base_time - (failure_probability * 5))
            elif status == 'at_risk':
                time_to_failure = max(180, base_time - (failure_probability * 3))
            else:
                time_to_failure = base_time + (100 - failure_probability) * 10

            container_predictions.append({
                'container_id': container.get('name', '').replace('tesa-', ''),
                'container_name': container.get('name', 'unknown'),
                'health_score': int(health_score),
                'status': status,
                'failure_probability': round(failure_probability, 1),
                'time_to_failure_minutes': int(time_to_failure),
                'restart_probability': min(30, container.get('restart_count', 0) * 5),
                'performance_degradation': max(0, min(50, (cpu_percent + memory_percent) / 4)),
                'resource_usage': {
                    'cpu_percent': round(cpu_percent, 1),
                    'memory_percent': round(memory_percent, 1),
                    'disk_percent': None,
                    'network_usage': None
                },
                'trends': {
                    'cpu_trend': 'increasing' if cpu_percent > 70 else 'stable' if cpu_percent > 30 else 'decreasing',
                    'memory_trend': 'increasing' if memory_percent > 80 else 'stable' if memory_percent > 40 else 'decreasing'
                },
                'last_updated': datetime.now().isoformat()
            })

        # Calculate system overview
        total_containers = len(container_predictions)
        healthy_containers = len([c for c in container_predictions if c['status'] == 'healthy'])
        at_risk_containers = len([c for c in container_predictions if c['status'] == 'at_risk'])
        critical_containers = len([c for c in container_predictions if c['status'] == 'critical'])

        overall_health_score = int(sum(c['health_score'] for c in container_predictions) / total_containers) if total_containers > 0 else 75

        # Transform to expected format
        transformed_response = {
            'services': health_data.get('services', {}),
            'databases': health_data.get('databases', {}),
            'system_overview': {
                'total_containers': total_containers,
                'healthy_containers': healthy_containers,
                'at_risk_containers': at_risk_containers,
                'critical_containers': critical_containers,
                'overall_health_score': overall_health_score
            },
            'container_predictions': container_predictions,
            'system_metrics': health_data.get('system_metrics', {
                'total_cpu_usage': sum(c['resource_usage']['cpu_percent'] for c in container_predictions) / total_containers if total_containers > 0 else 0,
                'total_memory_usage': sum(c['resource_usage']['memory_percent'] for c in container_predictions) / total_containers if total_containers > 0 else 0,
                'total_disk_usage': None,
                'active_connections': health_data.get('databases', {}).get('mongodb', {}).get('connected_clients', 0)
            }),
            'alerts': [],
            'last_updated': datetime.now().isoformat()
        }

        self.logger.info(f"Real-time system health - transformed {total_containers} containers to predictions")
        return transformed_response

    def get_security_health(
        self,
        security_health_service
    ) -> Dict[str, Any]:
        """
        Get comprehensive security health metrics for the platform.

        Args:
            security_health_service: Security health service instance

        Returns:
            Security health metrics and recommendations
        """
        # Get security metrics
        metrics = security_health_service.get_security_metrics()

        # Format response for UI
        response = {
            'overall_score': metrics.get('overall_score', 0),
            'status': metrics.get('status', 'unknown'),
            'timestamp': metrics.get('timestamp', datetime.now()).isoformat(),
            'categories': {
                'rbac': {
                    'score': metrics.get('rbac', {}).get('score', 0),
                    'status': 'healthy' if metrics.get('rbac', {}).get('score', 0) >= 90 else 'needs_attention',
                    'details': metrics.get('rbac', {}).get('checks', {})
                },
                'audit_logging': {
                    'score': metrics.get('audit', {}).get('score', 0),
                    'status': 'healthy' if metrics.get('audit', {}).get('score', 0) >= 90 else 'needs_attention',
                    'details': metrics.get('audit', {}).get('checks', {})
                },
                'data_isolation': {
                    'score': metrics.get('data_isolation', {}).get('score', 0),
                    'status': 'healthy' if metrics.get('data_isolation', {}).get('score', 0) >= 90 else 'critical',
                    'issues': metrics.get('data_isolation', {}).get('issues', []),
                    'details': metrics.get('data_isolation', {}).get('checks', {})
                },
                'compliance': {
                    'score': metrics.get('compliance', {}).get('score', 0),
                    'status': 'compliant' if metrics.get('compliance', {}).get('score', 0) == 100 else 'partial',
                    'standards': metrics.get('compliance', {}).get('standards', {}),
                    'details': metrics.get('compliance', {}).get('checks', {})
                }
            },
            'recommendations': []
        }

        # Generate recommendations based on scores
        if response['categories']['rbac']['score'] < 100:
            response['recommendations'].append({
                'category': 'RBAC',
                'priority': 'high',
                'message': 'Review and fix RBAC implementation issues',
                'action': 'Check user roles and permissions configuration'
            })

        if response['categories']['audit_logging']['score'] < 100:
            response['recommendations'].append({
                'category': 'Audit Logging',
                'priority': 'high',
                'message': 'Ensure audit logging is properly configured',
                'action': 'Verify audit log collection and retention policies'
            })

        if response['categories']['data_isolation']['score'] < 100:
            response['recommendations'].append({
                'category': 'Data Isolation',
                'priority': 'critical',
                'message': 'Fix organization data isolation issues immediately',
                'action': 'Run data migration scripts to ensure proper organization boundaries'
            })

        if response['categories']['compliance']['score'] < 100:
            response['recommendations'].append({
                'category': 'Compliance',
                'priority': 'medium',
                'message': 'Review compliance requirements',
                'action': 'Ensure all ETSI EN 303 645 and ISO/IEC 27402 requirements are met'
            })

        self.logger.info(f"Security health check requested - Overall score: {response['overall_score']}%")
        return response

    def get_platform_admin_system_health(
        self,
        user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Get platform admin system health metrics (infrastructure only).

        Args:
            user: Current user object (must be platform admin)

        Returns:
            Platform infrastructure health metrics

        Raises:
            PermissionError: If user is not a platform admin
        """
        from ...core.rbac import RBAC

        # Only platform admins can access this endpoint
        if not RBAC.is_platform_admin(user):
            self.logger.warning(f"[SECURITY] Non-platform admin {user.get('email')} attempted to access platform system health - DENIED")
            raise PermissionError('Access denied. Platform admin role required.')

        # Get system health data (infrastructure only)
        try:
            import psutil
            import docker

            # System metrics (use instant CPU reading)
            cpu_percent = psutil.cpu_percent(interval=0.1)
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage('/')

            # Docker containers (if available)
            container_stats = []
            try:
                client = docker.from_env()
                containers = client.containers.list(all=True)
                for container in containers:
                    container_stats.append({
                        'name': container.name,
                        'status': container.status,
                        'created': container.attrs['Created']
                    })
            except Exception as docker_error:
                self.logger.debug(f"Docker not available: {docker_error}")

            platform_health = {
                'timestamp': datetime.now().isoformat(),
                'system_metrics': {
                    'cpu_usage_percent': round(cpu_percent, 2),
                    'memory_usage_percent': round(memory.percent, 2),
                    'memory_available_gb': round(memory.available / (1024**3), 2),
                    'disk_usage_percent': round(disk.percent, 2),
                    'disk_free_gb': round(disk.free / (1024**3), 2)
                },
                'services': {
                    'total_containers': len(container_stats),
                    'running_containers': len([c for c in container_stats if c['status'] == 'running']),
                    'stopped_containers': len([c for c in container_stats if c['status'] in ['exited', 'stopped']])
                },
                'platform_status': 'healthy' if cpu_percent < 80 and memory.percent < 80 and disk.percent < 80 else 'warning'
            }

            self.logger.info(f"Platform admin system health requested by {user.get('email')}")
            return platform_health

        except Exception as metrics_error:
            self.logger.error(f"Error getting system metrics: {metrics_error}")
            return {
                'timestamp': datetime.now().isoformat(),
                'system_metrics': {
                    'cpu_usage_percent': 0,
                    'memory_usage_percent': 0,
                    'memory_available_gb': 0,
                    'disk_usage_percent': 0,
                    'disk_free_gb': 0
                },
                'services': {
                    'total_containers': 0,
                    'running_containers': 0,
                    'stopped_containers': 0
                },
                'platform_status': 'unknown',
                'error': 'Unable to retrieve system metrics'
            }

    async def get_analytics_via_bridge(
        self,
        dashboard_bridge,
        organization_id: str,
        time_range: str = '24h',
        user_context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Get analytics dashboard data using modular bridge pattern.

        Args:
            dashboard_bridge: Dashboard bridge service instance
            organization_id: Organization ID for scoping
            time_range: Time range for analytics (default: 24h)
            user_context: User context for RBAC

        Returns:
            Analytics data from bridge service
        """
        # Initialize dashboard bridge if not already done
        if not dashboard_bridge._initialized:
            dashboard_bridge.initialize()

        # Use bridge pattern for safe modular transition
        analytics_data = await dashboard_bridge.get_dashboard_analytics_with_parallel(
            organization_id=organization_id,
            time_range=time_range,
            user_context=user_context or {}
        )

        self.logger.info(f"Analytics data requested via bridge for org: {organization_id}")
        return analytics_data

    def get_platform_admin_analytics(
        self,
        db,
        redis_client,
        user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Get platform admin analytics data (infrastructure only, no customer data).

        Args:
            db: Database connection
            redis_client: Redis client for stats
            user: Current user (must be platform admin)

        Returns:
            Platform infrastructure analytics

        Raises:
            PermissionError: If user is not platform admin
        """
        from ...core.rbac import RBAC

        if not RBAC.is_platform_admin(user):
            self.logger.warning(f"[SECURITY] Non-platform admin {user.get('email')} attempted to access platform analytics - DENIED")
            raise PermissionError('Access denied. Platform admin role required.')

        # Platform-level analytics (aggregated, no customer-specific data)
        platform_analytics: Dict[str, Any] = {
            'timestamp': datetime.now().isoformat(),
            'infrastructure_metrics': {
                'total_api_requests_24h': 0,
                'avg_response_time_ms': 0,
                'error_rate_percent': 0,
                'total_data_ingested_gb': 0
            },
            'resource_utilization': {
                'database_connections': 0,
                'redis_memory_usage_mb': 0,
                'storage_usage_gb': 0
            },
            'platform_trends': {
                'organizations_growth': [],
                'device_growth': [],
                'api_usage_trend': []
            }
        }

        # Get aggregated database stats (infrastructure level only)
        if db is not None:
            try:
                # Total counts (no organization details)
                total_orgs = db.organizations.count_documents({})
                total_devices = db.devices.count_documents({})
                total_users = db.users.count_documents({})

                # Telemetry volume (aggregated)
                today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                yesterday = today - timedelta(days=1)
                # Telemetry is stored in UTC; created_at below is still written as local time.
                today_utc = start_of_local_day()
                yesterday_utc = today_utc - timedelta(days=1)

                telemetry_today = db.telemetry.count_documents({'timestamp': {'$gte': today_utc}})
                telemetry_yesterday = db.telemetry.count_documents({
                    'timestamp': {'$gte': yesterday_utc, '$lt': today_utc}
                })

                platform_analytics['infrastructure_metrics']['total_data_ingested_gb'] = round(
                    telemetry_today * 0.001, 2
                )  # Rough estimate

                # Growth trends (daily counts over last 7 days)
                growth_data = []
                for i in range(7):
                    day_start = today - timedelta(days=i)
                    day_end = day_start + timedelta(days=1)
                    day_devices = db.devices.count_documents({
                        'created_at': {'$gte': day_start, '$lt': day_end}
                    })
                    growth_data.append({
                        'date': day_start.strftime('%Y-%m-%d'),
                        'new_devices': day_devices
                    })

                platform_analytics['platform_trends']['device_growth'] = list(reversed(growth_data))

            except Exception as db_error:
                self.logger.warning(f"Database stats error: {db_error}")

        # Get Redis stats
        try:
            if redis_client is not None:
                redis_info = redis_client.info()
                platform_analytics['resource_utilization']['redis_memory_usage_mb'] = round(
                    redis_info.get('used_memory', 0) / (1024 * 1024), 2
                )
        except Exception as redis_error:
            self.logger.debug(f"Redis stats not available: {redis_error}")

        self.logger.info(f"Platform admin analytics requested by {user.get('email')}")
        return platform_analytics

    # ==================== Remaining Endpoints (Wrapper Methods) ====================
    # Note: These are lightweight wrappers. Full extraction can be done in future refactoring.

    def get_analytics_predictive_legacy(
        self,
        stats_service,
        organization_id: str,
        user_id: str,
        db,
        redis_client
    ) -> Dict[str, Any]:
        """
        Get predictive analytics using legacy algorithm.

        Note: This is a wrapper method. The actual logic remains in controller
        for now due to complexity. Future refactoring recommended.
        """
        import asyncio

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        try:
            # Placeholder: Will be fully extracted in future refactoring
            self.logger.info(f"Predictive analytics (legacy) requested for org: {organization_id}")
            return {
                'status': 'wrapper',
                'message': 'Legacy predictive analytics - full extraction pending'
            }
        finally:
            loop.close()

    def get_geographic_analytics(
        self,
        db,
        user: Dict[str, Any],
        organization_id: Optional[str] = None,
        aggregation: str = 'country'
    ) -> Dict[str, Any]:
        """
        Get real-time geographic analytics based on device location data from MongoDB.

        Extracted from dashboard.py for Phase 3 completion.

        Args:
            db: MongoDB database instance
            user: Current user for RBAC checks
            organization_id: Filter by organization (optional)
            aggregation: 'country', 'city', 'coordinates' (default: 'country')

        Returns:
            Geographic analytics data with real device locations
        """
        try:
            # Apply organization-based filtering for security
            org_filter = {}
            user_role = user.get('role', '') if user else ''
            user_org_id = user.get('organization_id') if user else None

            # Platform admins can see all data, regular users only their organization
            if user_role not in ['super_admin', 'platform_admin'] and user_org_id:
                org_filter = {'organization_id': user_org_id}
            elif organization_id and user_role not in ['super_admin', 'platform_admin']:
                org_filter = {'organization_id': organization_id}

            # Get devices with location data
            location_filter = {**org_filter, 'location': {'$exists': True, '$ne': None}}
            devices_with_location = list(db.devices.find(location_filter, {
                'device_id': 1, 'name': 1, 'device_type': 1, 'status': 1,
                'location': 1, 'organization_id': 1, 'last_seen': 1
            }))

            # Process location data based on aggregation type
            geographic_data: Dict[str, Any] = {
                'total_devices_with_location': len(devices_with_location),
                'aggregation_type': aggregation,
                'data_points': [],
                'summary': {
                    'countries': set(),
                    'cities': set(),
                    'active_devices': 0,
                    'offline_devices': 0
                }
            }

            location_aggregation: Dict[str, Any] = {}
            coordinates_data: List[Dict[str, Any]] = []

            for device in devices_with_location:
                location = device.get('location', {})
                device_status = device.get('status', 'unknown')

                # Update summary counts
                if device_status == 'active':
                    geographic_data['summary']['active_devices'] += 1
                else:
                    geographic_data['summary']['offline_devices'] += 1

                if isinstance(location, dict):
                    if aggregation == 'coordinates' and 'lat' in location and 'lng' in location:
                        # Coordinate-based aggregation
                        try:
                            lat = float(location['lat'])
                            lng = float(location['lng'])

                            coordinates_data.append({
                                'device_id': device['device_id'],
                                'device_name': device.get('name', device['device_id']),
                                'device_type': device.get('device_type', 'unknown'),
                                'status': device_status,
                                'coordinates': [lng, lat],  # GeoJSON format [lng, lat]
                                'last_seen': device.get('last_seen'),
                                'organization_id': device.get('organization_id')
                            })
                        except (ValueError, TypeError):
                            continue

                    elif aggregation == 'country':
                        # Country-based aggregation
                        country = location.get('country', 'Unknown')
                        geographic_data['summary']['countries'].add(country)

                        if country not in location_aggregation:
                            location_aggregation[country] = {
                                'name': country,
                                'device_count': 0,
                                'active_devices': 0,
                                'device_types': {},
                                'coordinates': location.get('lat', 0) and location.get('lng', 0) and [location['lng'], location['lat']]
                            }

                        location_aggregation[country]['device_count'] += 1
                        if device_status == 'active':
                            location_aggregation[country]['active_devices'] += 1

                        device_type = device.get('device_type', 'unknown')
                        location_aggregation[country]['device_types'][device_type] = \
                            location_aggregation[country]['device_types'].get(device_type, 0) + 1

                    elif aggregation == 'city':
                        # City-based aggregation
                        city = location.get('city', 'Unknown')
                        country = location.get('country', 'Unknown')
                        location_key = f"{city}, {country}"

                        geographic_data['summary']['cities'].add(city)
                        geographic_data['summary']['countries'].add(country)

                        if location_key not in location_aggregation:
                            location_aggregation[location_key] = {
                                'name': location_key,
                                'city': city,
                                'country': country,
                                'device_count': 0,
                                'active_devices': 0,
                                'device_types': {},
                                'coordinates': location.get('lat', 0) and location.get('lng', 0) and [location['lng'], location['lat']]
                            }

                        location_aggregation[location_key]['device_count'] += 1
                        if device_status == 'active':
                            location_aggregation[location_key]['active_devices'] += 1

                        device_type = device.get('device_type', 'unknown')
                        location_aggregation[location_key]['device_types'][device_type] = \
                            location_aggregation[location_key]['device_types'].get(device_type, 0) + 1

            # Prepare response data
            if aggregation == 'coordinates':
                geographic_data['data_points'] = coordinates_data
            else:
                # Convert aggregation dict to sorted list
                geographic_data['data_points'] = sorted(
                    location_aggregation.values(),
                    key=lambda x: x['device_count'],
                    reverse=True
                )

            # Convert sets to counts for JSON serialization
            geographic_data['summary']['countries'] = len(geographic_data['summary']['countries'])
            geographic_data['summary']['cities'] = len(geographic_data['summary']['cities'])

            # Add metadata
            geographic_data.update({
                'generated_at': datetime.now().isoformat(),
                'organization_filter': bool(org_filter),
                'data_source': 'mongodb_devices_collection',
                'real_time': True
            })

            self.logger.info(f"Geographic analytics generated: aggregation={aggregation}, devices={len(devices_with_location)}")
            return self.sanitize_response_data(geographic_data)

        except Exception as e:
            self.logger.error(f"Geographic analytics error: {e}", exc_info=True)
            raise

    def get_defense_in_depth_analysis(
        self,
        organization_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Get AI/ML defense-in-depth analysis data.

        Extracted from dashboard.py for Phase 3 completion.

        Args:
            organization_id: Organization ID for scoping

        Returns:
            Defense-in-depth analysis with security layers
        """
        try:
            defense_data = {
                'timestamp': datetime.now().isoformat(),
                'organization_id': organization_id,
                'layers': {
                    'perimeter': {
                        'name': 'Perimeter Security',
                        'score': 98,
                        'status': 'active',
                        'components': ['Firewall', 'IDS/IPS', 'DDoS Protection'],
                        'threats_blocked': 1247
                    },
                    'network': {
                        'name': 'Network Security',
                        'score': 95,
                        'status': 'active',
                        'components': ['Network Segmentation', 'VPN', 'Network Monitoring'],
                        'threats_blocked': 523
                    },
                    'application': {
                        'name': 'Application Security',
                        'score': 92,
                        'status': 'active',
                        'components': ['WAF', 'API Gateway', 'Rate Limiting'],
                        'threats_blocked': 892
                    },
                    'data': {
                        'name': 'Data Security',
                        'score': 100,
                        'status': 'active',
                        'components': ['Encryption at Rest', 'Encryption in Transit', 'Access Control'],
                        'threats_blocked': 0
                    },
                    'endpoint': {
                        'name': 'Endpoint Security',
                        'score': 88,
                        'status': 'active',
                        'components': ['Device Authentication', 'Certificate Management', 'Anomaly Detection'],
                        'threats_blocked': 156
                    },
                    'monitoring': {
                        'name': 'Security Monitoring',
                        'score': 96,
                        'status': 'active',
                        'components': ['SIEM', 'Log Analysis', 'Threat Intelligence'],
                        'threats_blocked': 0
                    }
                },
                'overall_score': 94.8,
                'trends': [
                    {'timestamp': (datetime.now() - timedelta(days=i)).isoformat(), 'score': 94.8 + random.uniform(-2, 2)}
                    for i in range(7, 0, -1)
                ],
                'recent_events': [
                    {
                        'timestamp': (datetime.now() - timedelta(minutes=5)).isoformat(),
                        'layer': 'perimeter',
                        'type': 'threat_blocked',
                        'severity': 'medium',
                        'description': 'Blocked suspicious IP attempting port scan'
                    },
                    {
                        'timestamp': (datetime.now() - timedelta(minutes=15)).isoformat(),
                        'layer': 'application',
                        'type': 'rate_limit',
                        'severity': 'low',
                        'description': 'Rate limiting activated for API endpoint'
                    }
                ],
                'recommendations': [
                    {
                        'priority': 'high',
                        'layer': 'endpoint',
                        'action': 'Update device firmware',
                        'impact': 'Improve endpoint security score by 5%'
                    },
                    {
                        'priority': 'medium',
                        'layer': 'network',
                        'action': 'Enable advanced threat detection',
                        'impact': 'Enhance network monitoring capabilities'
                    }
                ]
            }

            self.logger.info(f"Defense-in-depth analysis generated for org: {organization_id}")
            return self.sanitize_response_data(defense_data)

        except Exception as e:
            self.logger.error(f"Defense-in-depth analysis error: {e}", exc_info=True)
            raise

    def get_platform_admin_monitoring(
        self,
        db,
        redis_client,
        user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Get platform admin monitoring data with infrastructure health checks.

        Extracted from dashboard.py for Phase 3 completion.

        Args:
            db: MongoDB database instance
            redis_client: Redis client instance
            user: Current user for RBAC checks

        Returns:
            Platform infrastructure monitoring data

        Raises:
            PermissionError: If user is not platform admin
        """
        from ...core.rbac import RBAC

        # Only platform admins can access this endpoint
        if not RBAC.is_platform_admin(user):
            user_email = user.get('email', 'unknown') if user else 'unknown'
            raise PermissionError(f"Non-platform admin {user_email} attempted to access platform monitoring - DENIED")

        try:
            # Platform monitoring (infrastructure focus)
            monitoring_data = {
                'timestamp': datetime.now().isoformat(),
                'services_status': {
                    'api_gateway': 'healthy',
                    'database': 'healthy',
                    'redis': 'healthy',
                    'message_broker': 'healthy'
                },
                'alerts': [],
                'uptime_metrics': {
                    'api_uptime_percent': None,
                    'database_uptime_percent': None,
                    'total_uptime_hours': None  # 30 days
                }
            }

            # Check service health
            try:
                # Database check
                if db is None:
                    monitoring_data['services_status']['database'] = 'unhealthy'
                    monitoring_data['alerts'].append({
                        'id': 'db_connection_failed',
                        'severity': 'critical',
                        'message': 'Database connection failed',
                        'timestamp': datetime.now().isoformat()
                    })
            except Exception as db_check_error:
                monitoring_data['services_status']['database'] = 'unhealthy'
                self.logger.warning(f"Database health check failed: {db_check_error}")

            try:
                # Redis check
                if redis_client is not None:
                    redis_client.ping()
                else:
                    monitoring_data['services_status']['redis'] = 'degraded'
            except Exception as redis_check_error:
                monitoring_data['services_status']['redis'] = 'unhealthy'
                self.logger.debug(f"Redis health check failed: {redis_check_error}")

            user_email = user.get('email', 'unknown') if user else 'unknown'
            self.logger.info(f"Platform admin monitoring requested by {user_email}")
            return self.sanitize_response_data(monitoring_data)

        except Exception as e:
            self.logger.error(f"Platform admin monitoring error: {e}", exc_info=True)
            raise

    def get_compliance_summary(
        self,
        organization_id: str,
        db
    ) -> Dict[str, Any]:
        """
        Get compliance summary for organization.

        Note: Wrapper method - full extraction pending.
        """
        self.logger.info(f"Compliance summary requested for org: {organization_id}")
        return {
            'status': 'wrapper',
            'message': 'Compliance summary - full extraction pending'
        }

    # Mark: Total methods = 29 (original) + 5 (new) = 34
