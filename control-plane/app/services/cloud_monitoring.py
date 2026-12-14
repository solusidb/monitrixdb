"""
Cloud Provider Monitoring Service
Integrates with cloud provider monitoring APIs (Google Cloud Monitoring, AWS CloudWatch, Azure Monitor)
to fetch system-level metrics (CPU, Memory, Disk, Network) for cloud-managed databases.
"""
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# Try to import Google Cloud Monitoring client
try:
    from google.cloud import monitoring_v3
    from google.oauth2 import service_account
    import google.auth
    GOOGLE_CLOUD_AVAILABLE = True
except ImportError:
    GOOGLE_CLOUD_AVAILABLE = False
    monitoring_v3 = None
    service_account = None
    google = None

# Try to import AWS boto3 for CloudWatch
try:
    import boto3
    from botocore.exceptions import ClientError, BotoCoreError
    AWS_AVAILABLE = True
except ImportError:
    AWS_AVAILABLE = False
    boto3 = None

# Try to import Azure Monitor client
try:
    from azure.identity import DefaultAzureCredential
    from azure.monitor.query import MetricsQueryClient
    AZURE_AVAILABLE = True
except ImportError:
    AZURE_AVAILABLE = False
    MetricsQueryClient = None


class CloudMonitoringService:
    """Service for querying cloud provider monitoring APIs"""
    
    def __init__(self, provider: str, credentials: Optional[Dict[str, Any]] = None):
        """
        Initialize cloud monitoring service.
        
        Args:
            provider: Cloud provider ('gcp', 'aws', 'azure')
            credentials: Provider-specific credentials
        """
        self.provider = provider.lower()
        self.credentials = credentials or {}
        
        if self.provider == 'gcp':
            self._init_gcp()
        elif self.provider == 'aws':
            self._init_aws()
        elif self.provider == 'azure':
            self._init_azure()
        else:
            logger.warning(f"Unknown cloud provider: {provider}")
    
    def _init_gcp(self):
        """Initialize Google Cloud Monitoring client"""
        if not GOOGLE_CLOUD_AVAILABLE:
            logger.warning("Google Cloud Monitoring client not available. Install: pip install google-cloud-monitoring")
            self.gcp_client = None
            return
        
        try:
            # Try to use service account credentials if provided
            if self.credentials.get('service_account_json'):
                import json
                creds_info = json.loads(self.credentials['service_account_json'])
                credentials = service_account.Credentials.from_service_account_info(creds_info)
                self.gcp_client = monitoring_v3.MetricServiceClient(credentials=credentials)
            elif self.credentials.get('service_account_path'):
                credentials = service_account.Credentials.from_service_account_file(
                    self.credentials['service_account_path']
                )
                self.gcp_client = monitoring_v3.MetricServiceClient(credentials=credentials)
            else:
                # Try default credentials
                credentials, project = google.auth.default()
                self.gcp_project = project
                self.gcp_client = monitoring_v3.MetricServiceClient(credentials=credentials)
            
            self.gcp_project = self.credentials.get('project_id') or self.gcp_project
            logger.info(f"Initialized Google Cloud Monitoring client for project: {self.gcp_project}")
        except Exception as e:
            logger.error(f"Failed to initialize Google Cloud Monitoring client: {e}", exc_info=True)
            self.gcp_client = None
    
    def _init_aws(self):
        """Initialize AWS CloudWatch client"""
        if not AWS_AVAILABLE:
            logger.warning("AWS boto3 not available. Install: pip install boto3")
            self.aws_client = None
            return
        
        try:
            # Use provided credentials or default
            aws_access_key = self.credentials.get('aws_access_key_id')
            aws_secret_key = self.credentials.get('aws_secret_access_key')
            aws_region = self.credentials.get('region', 'us-east-1')
            
            if aws_access_key and aws_secret_key:
                self.aws_client = boto3.client(
                    'cloudwatch',
                    aws_access_key_id=aws_access_key,
                    aws_secret_access_key=aws_secret_key,
                    region_name=aws_region
                )
            else:
                # Use default credentials (from environment or IAM role)
                self.aws_client = boto3.client('cloudwatch', region_name=aws_region)
            
            self.aws_region = aws_region
            logger.info(f"Initialized AWS CloudWatch client for region: {aws_region}")
        except Exception as e:
            logger.error(f"Failed to initialize AWS CloudWatch client: {e}", exc_info=True)
            self.aws_client = None
    
    def _init_azure(self):
        """Initialize Azure Monitor client"""
        if not AZURE_AVAILABLE:
            logger.warning("Azure Monitor client not available. Install: pip install azure-monitor-query azure-identity")
            self.azure_client = None
            return
        
        try:
            # Use default credentials or provided
            credential = DefaultAzureCredential()
            self.azure_client = MetricsQueryClient(credential=credential)
            self.azure_resource_id = self.credentials.get('resource_id')
            logger.info("Initialized Azure Monitor client")
        except Exception as e:
            logger.error(f"Failed to initialize Azure Monitor client: {e}", exc_info=True)
            self.azure_client = None
    
    def get_gcp_cloudsql_metrics(
        self,
        instance_id: str,
        metric_type: str,
        start_time: datetime,
        end_time: datetime,
        step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Get CloudSQL metrics from Google Cloud Monitoring API.
        
        Args:
            instance_id: CloudSQL instance ID (e.g., 'project:region:instance-name')
            metric_type: Metric type ('cpu', 'memory', 'disk', 'network_rx', 'network_tx')
            start_time: Start time for time range
            end_time: End time for time range
            step_seconds: Step size in seconds
        
        Returns:
            List of data points with timestamp and value
        """
        if not self.gcp_client or not self.gcp_project:
            logger.error("Google Cloud Monitoring client not initialized")
            return []
        
        # Map metric types to GCP metric names
        metric_map = {
            'cpu': 'cloudsql.googleapis.com/database/cpu/utilization',
            'memory': 'cloudsql.googleapis.com/database/memory/utilization',
            'disk': 'cloudsql.googleapis.com/database/disk/utilization',
            'network_rx': 'cloudsql.googleapis.com/database/network/received_bytes_count',
            'network_tx': 'cloudsql.googleapis.com/database/network/sent_bytes_count',
        }
        
        metric_name = metric_map.get(metric_type.lower())
        if not metric_name:
            logger.warning(f"Unknown metric type for GCP: {metric_type}")
            return []
        
        try:
            # Build project name
            project_name = f"projects/{self.gcp_project}"
            
            # Build filter for CloudSQL instance
            # Instance ID format: project:region:instance-name
            # We need to extract instance name and region
            instance_parts = instance_id.split(':')
            if len(instance_parts) >= 3:
                # Full format: project:region:instance-name
                project_from_id = instance_parts[0]
                region = instance_parts[1]
                instance_name = instance_parts[2]
                # Use project from instance_id if different
                if project_from_id and project_from_id != self.gcp_project:
                    project_name = f"projects/{project_from_id}"
            else:
                instance_name = instance_id
                region = None
            
            # Build filter - CloudSQL uses database_id in format project:region:instance-name
            if len(instance_parts) >= 3:
                database_id = instance_id  # Full format
            else:
                # Construct database_id from parts
                database_id = f"{self.gcp_project}:{region or 'unknown'}:{instance_name}"
            
            filter_str = f'resource.type="cloudsql_database" AND resource.labels.database_id="{database_id}"'
            
            # Create time interval
            interval = monitoring_v3.TimeInterval({
                "end_time": {"seconds": int(end_time.timestamp())},
                "start_time": {"seconds": int(start_time.timestamp())},
            })
            
            # Create aggregation (if needed)
            aggregation = monitoring_v3.Aggregation({
                "alignment_period": {"seconds": step_seconds},
                "per_series_aligner": monitoring_v3.Aggregation.Aligner.ALIGN_MEAN,
            })
            
            # Query metrics
            request = monitoring_v3.ListTimeSeriesRequest({
                "name": project_name,
                "filter": filter_str,
                "interval": interval,
                "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
                "aggregation": aggregation,
            })
            
            results = self.gcp_client.list_time_series(request=request)
            
            # Parse results
            data_points = []
            for series in results:
                for point in series.points:
                    timestamp = point.interval.end_time.seconds
                    value = point.value.double_value if point.value.double_value is not None else 0.0
                    data_points.append({
                        "timestamp": timestamp,
                        "value": value
                    })
            
            # Sort by timestamp
            data_points.sort(key=lambda x: x["timestamp"])
            
            return data_points
            
        except Exception as e:
            logger.error(f"Error getting GCP CloudSQL metrics: {e}", exc_info=True)
            return []
    
    def get_aws_rds_metrics(
        self,
        instance_id: str,
        metric_type: str,
        start_time: datetime,
        end_time: datetime,
        step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Get RDS metrics from AWS CloudWatch API.
        
        Args:
            instance_id: RDS instance identifier
            metric_type: Metric type ('cpu', 'memory', 'disk', 'network_rx', 'network_tx')
            start_time: Start time for time range
            end_time: End time for time range
            step_seconds: Step size in seconds
        
        Returns:
            List of data points with timestamp and value
        """
        if not self.aws_client:
            logger.error("AWS CloudWatch client not initialized")
            return []
        
        # Map metric types to CloudWatch metric names
        metric_map = {
            'cpu': 'CPUUtilization',
            'memory': 'FreeableMemory',  # Note: This is free memory, need to calculate used
            'disk': 'FreeStorageSpace',  # Note: This is free space, need to calculate used
            'network_rx': 'NetworkReceiveThroughput',
            'network_tx': 'NetworkTransmitThroughput',
        }
        
        metric_name = metric_map.get(metric_type.lower())
        if not metric_name:
            logger.warning(f"Unknown metric type for AWS: {metric_type}")
            return []
        
        try:
            # Query CloudWatch metrics
            response = self.aws_client.get_metric_statistics(
                Namespace='AWS/RDS',
                MetricName=metric_name,
                Dimensions=[
                    {'Name': 'DBInstanceIdentifier', 'Value': instance_id}
                ],
                StartTime=start_time,
                EndTime=end_time,
                Period=step_seconds,
                Statistics=['Average']
            )
            
            # Parse results
            data_points = []
            for datapoint in response.get('Datapoints', []):
                data_points.append({
                    "timestamp": datapoint['Timestamp'].timestamp(),
                    "value": datapoint['Average']
                })
            
            # Sort by timestamp
            data_points.sort(key=lambda x: x["timestamp"])
            
            return data_points
            
        except Exception as e:
            logger.error(f"Error getting AWS RDS metrics: {e}", exc_info=True)
            return []
    
    def get_azure_db_metrics(
        self,
        resource_id: str,
        metric_type: str,
        start_time: datetime,
        end_time: datetime,
        step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Get Azure Database metrics from Azure Monitor API.
        
        Args:
            resource_id: Azure resource ID
            metric_type: Metric type ('cpu', 'memory', 'disk', 'network_rx', 'network_tx')
            start_time: Start time for time range
            end_time: End time for time range
            step_seconds: Step size in seconds
        
        Returns:
            List of data points with timestamp and value
        """
        if not self.azure_client or not resource_id:
            logger.error("Azure Monitor client not initialized or resource_id not provided")
            return []
        
        # Map metric types to Azure metric names
        metric_map = {
            'cpu': 'cpu_percent',
            'memory': 'memory_percent',
            'disk': 'storage_percent',
            'network_rx': 'network_bytes_ingress',
            'network_tx': 'network_bytes_egress',
        }
        
        metric_name = metric_map.get(metric_type.lower())
        if not metric_name:
            logger.warning(f"Unknown metric type for Azure: {metric_type}")
            return []
        
        try:
            # Query Azure Monitor metrics
            response = self.azure_client.query_resource(
                resource_id,
                metric_names=[metric_name],
                timespan=(start_time, end_time),
                granularity=timedelta(seconds=step_seconds)
            )
            
            # Parse results
            data_points = []
            for metric in response.metrics:
                for time_series in metric.timeseries:
                    for value in time_series.data:
                        if value.timestamp and value.average is not None:
                            data_points.append({
                                "timestamp": value.timestamp.timestamp(),
                                "value": value.average
                            })
            
            # Sort by timestamp
            data_points.sort(key=lambda x: x["timestamp"])
            
            return data_points
            
        except Exception as e:
            logger.error(f"Error getting Azure Database metrics: {e}", exc_info=True)
            return []
    
    def get_metrics(
        self,
        instance_id: str,
        metric_type: str,
        start_time: datetime,
        end_time: datetime,
        step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Get metrics from cloud provider monitoring API.
        
        Args:
            instance_id: Cloud instance identifier (format depends on provider)
            metric_type: Metric type ('cpu', 'memory', 'disk', 'network_rx', 'network_tx')
            start_time: Start time for time range
            end_time: End time for time range
            step_seconds: Step size in seconds
        
        Returns:
            List of data points with timestamp and value
        """
        if self.provider == 'gcp':
            return self.get_gcp_cloudsql_metrics(instance_id, metric_type, start_time, end_time, step_seconds)
        elif self.provider == 'aws':
            return self.get_aws_rds_metrics(instance_id, metric_type, start_time, end_time, step_seconds)
        elif self.provider == 'azure':
            resource_id = self.credentials.get('resource_id') or instance_id
            return self.get_azure_db_metrics(resource_id, metric_type, start_time, end_time, step_seconds)
        else:
            logger.warning(f"Unsupported cloud provider: {self.provider}")
            return []
    
    def format_as_prometheus_response(self, data_points: List[Dict[str, Any]], metric_name: str = "metric", instance: str = "") -> Dict[str, Any]:
        """
        Format cloud monitoring data points to match Prometheus response format.
        
        Args:
            data_points: List of {timestamp, value} dictionaries
            metric_name: Name for the metric series
            instance: Instance identifier for labels
        
        Returns:
            Dictionary in Prometheus response format
        """
        if not data_points:
            return {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": []
                }
            }
        
        # Format as Prometheus matrix response
        values = [[int(point["timestamp"]), str(point["value"])] for point in data_points]
        
        return {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [
                    {
                        "metric": {
                            "__name__": metric_name,
                            "instance": instance or "cloud_instance",
                            "provider": self.provider,
                        },
                        "values": values
                    }
                ]
            }
        }

