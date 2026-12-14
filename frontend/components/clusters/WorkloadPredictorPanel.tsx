"use client";

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  TrendingUp, RefreshCw, Loader2, AlertCircle, Activity,
  Clock, AlertTriangle, CheckCircle2, BarChart3, ArrowUp,
  ArrowDown, Minus, Calendar, Target, Zap
} from 'lucide-react';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, AreaChart, Area, BarChart, Bar, Cell } from 'recharts';

interface WorkloadPredictorPanelProps {
  clusterId: string;
}

interface TimeSeriesPoint {
  timestamp: string;
  value: number;
}

interface PredictionPoint {
  timestamp: string;
  predicted_value: number;
  lower_bound: number;
  upper_bound: number;
  confidence: number;
}

interface WorkloadForecast {
  metric_name: string;
  current_value: number;
  historical_data: TimeSeriesPoint[];
  predictions: PredictionPoint[];
  trend: string;
  trend_slope: number;
  seasonal_patterns: any[];
  anomalies: TimeSeriesPoint[];
}

interface CapacityPrediction {
  resource: string;
  current_usage: number;
  current_capacity: number;
  usage_percentage: number;
  predicted_exhaustion_date: string | null;
  days_until_exhaustion: number | null;
  growth_rate_per_day: number;
  recommendation: string;
  urgency: string;
}

interface AnomalyAlert {
  metric: string;
  timestamp: string;
  expected_value: number;
  actual_value: number;
  deviation_pct: number;
  severity: string;
  description: string;
}

interface PeakLoadPrediction {
  metric: string;
  next_peak_time: string;
  predicted_peak_value: number;
  current_value: number;
  increase_from_current: number;
  preparation_recommendations: string[];
}

interface WorkloadPredictionResponse {
  cluster_id: string;
  generated_at: string;
  forecast_horizon_hours: number;
  connection_forecast: WorkloadForecast;
  query_load_forecast: WorkloadForecast;
  capacity_predictions: CapacityPrediction[];
  peak_predictions: PeakLoadPrediction[];
  detected_anomalies: AnomalyAlert[];
  overall_health: string;
  summary: string;
}

const COLORS = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6'];

export function WorkloadPredictorPanel({ clusterId }: WorkloadPredictorPanelProps) {
  const [activeTab, setActiveTab] = useState<'forecast' | 'capacity' | 'anomalies' | 'peaks'>('forecast');
  const [forecastHours, setForecastHours] = useState(24);
  
  const { data: forecastData, isLoading, error, refetch } = useQuery<WorkloadPredictionResponse>({
    queryKey: ['workload-forecast', clusterId, forecastHours],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/workload-predictor/forecast?hours_forecast=${forecastHours}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || 'Failed to get forecast');
      }
      return res.json();
    },
    refetchInterval: 60000, // Refresh every minute
  });

  const { data: anomalyData } = useQuery({
    queryKey: ['workload-anomalies', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/workload-predictor/anomalies`);
      if (!res.ok) return null;
      return res.json();
    },
    refetchInterval: 30000,
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
        <span className="ml-2 text-gray-600 dark:text-gray-400">Loading forecast...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-red-600" />
          <p className="text-sm text-red-800 dark:text-red-300">
            {error instanceof Error ? error.message : 'Failed to load forecast'}
          </p>
          <button onClick={() => refetch()} className="ml-auto text-red-700 hover:underline text-sm">
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!forecastData) return null;

  const { connection_forecast, query_load_forecast, capacity_predictions, peak_predictions, detected_anomalies, overall_health, summary } = forecastData;

  // Prepare chart data
  const connectionChartData = [
    ...connection_forecast.historical_data.slice(-24).map(d => ({
      time: new Date(d.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      value: d.value,
      type: 'historical'
    })),
    ...connection_forecast.predictions.map(d => ({
      time: new Date(d.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      value: d.predicted_value,
      lower: d.lower_bound,
      upper: d.upper_bound,
      type: 'prediction'
    }))
  ];

  const getTrendIcon = (trend: string) => {
    switch (trend) {
      case 'increasing':
        return <ArrowUp className="h-4 w-4 text-red-500" />;
      case 'decreasing':
        return <ArrowDown className="h-4 w-4 text-green-500" />;
      default:
        return <Minus className="h-4 w-4 text-gray-500" />;
    }
  };

  const getHealthColor = (health: string) => {
    switch (health) {
      case 'healthy':
        return 'text-green-600 bg-green-100 dark:bg-green-900 dark:text-green-200';
      case 'warning':
        return 'text-yellow-600 bg-yellow-100 dark:bg-yellow-900 dark:text-yellow-200';
      case 'critical':
        return 'text-red-600 bg-red-100 dark:bg-red-900 dark:text-red-200';
      default:
        return 'text-gray-600 bg-gray-100 dark:bg-neutral-700 dark:text-gray-200';
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <TrendingUp className="h-5 w-5 text-green-500" />
            Workload Predictor
          </h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Time series forecasting and capacity planning
          </p>
        </div>
        <div className="flex items-center gap-3">
          <select
            value={forecastHours}
            onChange={(e) => setForecastHours(Number(e.target.value))}
            className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
          >
            <option value={12}>12 hours forecast</option>
            <option value={24}>24 hours forecast</option>
            <option value={48}>48 hours forecast</option>
            <option value={72}>72 hours forecast</option>
          </select>
          <button
            onClick={() => refetch()}
            className="flex items-center gap-2 rounded-lg bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
        </div>
      </div>

      {/* Health Status Banner */}
      <div className={`rounded-lg p-4 ${getHealthColor(overall_health)}`}>
        <div className="flex items-center gap-3">
          {overall_health === 'healthy' && <CheckCircle2 className="h-5 w-5" />}
          {overall_health === 'warning' && <AlertTriangle className="h-5 w-5" />}
          {overall_health === 'critical' && <AlertCircle className="h-5 w-5" />}
          <div>
            <p className="font-medium">System Status: {overall_health.toUpperCase()}</p>
            <p className="text-sm opacity-80">{summary}</p>
          </div>
        </div>
      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-gray-500">Current Connections</span>
            {getTrendIcon(connection_forecast.trend)}
          </div>
          <p className="text-3xl font-bold text-gray-900 dark:text-white">
            {connection_forecast.current_value}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            Trend: {connection_forecast.trend} ({connection_forecast.trend_slope > 0 ? '+' : ''}{connection_forecast.trend_slope.toFixed(2)}/hr)
          </p>
        </div>

        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-gray-500">Current TPS</span>
            {getTrendIcon(query_load_forecast.trend)}
          </div>
          <p className="text-3xl font-bold text-gray-900 dark:text-white">
            {query_load_forecast.current_value.toFixed(1)}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            Trend: {query_load_forecast.trend}
          </p>
        </div>

        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-gray-500">Anomalies Detected</span>
            <AlertTriangle className="h-4 w-4 text-yellow-500" />
          </div>
          <p className="text-3xl font-bold text-yellow-600 dark:text-yellow-400">
            {detected_anomalies.length}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            {detected_anomalies.filter(a => a.severity === 'high').length} high severity
          </p>
        </div>

        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-gray-500">Next Peak</span>
            <Clock className="h-4 w-4 text-blue-500" />
          </div>
          {peak_predictions.length > 0 ? (
            <>
              <p className="text-lg font-bold text-gray-900 dark:text-white">
                {new Date(peak_predictions[0].next_peak_time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
              </p>
              <p className="text-xs text-gray-500 mt-1">
                +{peak_predictions[0].increase_from_current.toFixed(0)}% from current
              </p>
            </>
          ) : (
            <p className="text-lg text-gray-500">No peaks predicted</p>
          )}
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="-mb-px flex space-x-4">
          {[
            { id: 'forecast', label: 'Forecast', icon: TrendingUp },
            { id: 'capacity', label: 'Capacity Planning', icon: BarChart3, count: capacity_predictions.filter(c => c.urgency !== 'healthy').length },
            { id: 'anomalies', label: 'Anomalies', icon: AlertTriangle, count: detected_anomalies.length },
            { id: 'peaks', label: 'Peak Predictions', icon: Zap, count: peak_predictions.length },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium ${
                activeTab === tab.id
                  ? 'border-green-500 text-green-600 dark:text-green-400'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
              {tab.count !== undefined && tab.count > 0 && (
                <span className={`ml-1 rounded-full px-2 py-0.5 text-xs ${
                  tab.id === 'anomalies' || tab.id === 'capacity'
                    ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
                    : 'bg-gray-100 dark:bg-neutral-700'
                }`}>
                  {tab.count}
                </span>
              )}
            </button>
          ))}
        </nav>
      </div>

      {/* Tab Content */}
      {activeTab === 'forecast' && (
        <div className="space-y-6">
          {/* Connection Forecast Chart */}
          <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
            <h4 className="font-medium text-gray-900 dark:text-white mb-4">Connection Forecast</h4>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={connectionChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#374151" opacity={0.2} />
                  <XAxis dataKey="time" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 10 }} />
                  <Tooltip />
                  <Area
                    type="monotone"
                    dataKey="value"
                    stroke="#3b82f6"
                    fill="#3b82f6"
                    fillOpacity={0.3}
                  />
                  <Area
                    type="monotone"
                    dataKey="upper"
                    stroke="#10b981"
                    fill="#10b981"
                    fillOpacity={0.1}
                    strokeDasharray="3 3"
                  />
                  <Area
                    type="monotone"
                    dataKey="lower"
                    stroke="#10b981"
                    fill="#10b981"
                    fillOpacity={0.1}
                    strokeDasharray="3 3"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
            <div className="flex justify-center gap-4 mt-2 text-xs text-gray-500">
              <span className="flex items-center gap-1">
                <span className="w-3 h-0.5 bg-blue-500"></span> Actual/Predicted
              </span>
              <span className="flex items-center gap-1">
                <span className="w-3 h-0.5 bg-green-500" style={{ borderStyle: 'dashed' }}></span> Confidence Bounds
              </span>
            </div>
          </div>

          {/* Seasonal Patterns */}
          {connection_forecast.seasonal_patterns.length > 0 && (
            <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <h4 className="font-medium text-gray-900 dark:text-white mb-3">Detected Patterns</h4>
              <div className="space-y-2">
                {connection_forecast.seasonal_patterns.map((pattern, idx) => (
                  <div key={idx} className="flex items-center gap-3 text-sm">
                    <span className="px-2 py-1 rounded bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200">
                      {pattern.pattern_type}
                    </span>
                    <span className="text-gray-600 dark:text-gray-400">{pattern.description}</span>
                    <span className="text-gray-500">Amplitude: {pattern.amplitude}x</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {activeTab === 'capacity' && (
        <div className="space-y-4">
          {capacity_predictions.map((cap, idx) => (
            <div
              key={idx}
              className={`rounded-lg border p-4 ${
                cap.urgency === 'critical'
                  ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                  : cap.urgency === 'warning'
                  ? 'border-yellow-200 bg-yellow-50 dark:border-yellow-900 dark:bg-yellow-950/20'
                  : 'border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800'
              }`}
            >
              <div className="flex items-start justify-between">
                <div>
                  <h5 className="font-medium text-gray-900 dark:text-white capitalize">
                    {cap.resource} Capacity
                  </h5>
                  <div className="mt-2">
                    <div className="flex items-center gap-4 text-sm">
                      <span className="text-gray-500">Usage:</span>
                      <div className="flex-1 max-w-xs">
                        <div className="h-2 bg-gray-200 rounded-full dark:bg-neutral-700">
                          <div
                            className={`h-full rounded-full ${
                              cap.usage_percentage > 80
                                ? 'bg-red-500'
                                : cap.usage_percentage > 60
                                ? 'bg-yellow-500'
                                : 'bg-green-500'
                            }`}
                            style={{ width: `${Math.min(100, cap.usage_percentage)}%` }}
                          />
                        </div>
                      </div>
                      <span className="font-medium">{cap.usage_percentage.toFixed(1)}%</span>
                    </div>
                    <p className="text-sm text-gray-600 dark:text-gray-400 mt-2">
                      {cap.current_usage.toLocaleString()} / {cap.current_capacity.toLocaleString()}
                      {cap.resource === 'storage' && ' GB'}
                    </p>
                  </div>
                </div>
                <span className={`px-2 py-1 rounded text-xs font-medium ${
                  cap.urgency === 'critical'
                    ? 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200'
                    : cap.urgency === 'warning'
                    ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
                    : 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200'
                }`}>
                  {cap.urgency.toUpperCase()}
                </span>
              </div>
              
              <div className="mt-3 pt-3 border-t border-gray-200 dark:border-neutral-700">
                <p className="text-sm text-gray-600 dark:text-gray-400">{cap.recommendation}</p>
                {cap.days_until_exhaustion !== null && (
                  <p className="text-xs text-red-600 mt-1">
                    ⚠️ Exhaustion in {cap.days_until_exhaustion} days at current growth rate
                  </p>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {activeTab === 'anomalies' && (
        <div className="space-y-3">
          {detected_anomalies.length === 0 ? (
            <div className="text-center py-8 text-gray-500">
              <CheckCircle2 className="h-12 w-12 mx-auto text-green-500 mb-2" />
              <p>No anomalies detected. System is operating normally.</p>
            </div>
          ) : (
            detected_anomalies.map((anomaly, idx) => (
              <div
                key={idx}
                className={`rounded-lg border p-4 ${
                  anomaly.severity === 'high'
                    ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                    : anomaly.severity === 'medium'
                    ? 'border-yellow-200 bg-yellow-50 dark:border-yellow-900 dark:bg-yellow-950/20'
                    : 'border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800'
                }`}
              >
                <div className="flex items-start justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className={`px-2 py-1 rounded text-xs font-medium ${
                        anomaly.severity === 'high'
                          ? 'bg-red-100 text-red-800'
                          : anomaly.severity === 'medium'
                          ? 'bg-yellow-100 text-yellow-800'
                          : 'bg-gray-100 text-gray-800'
                      }`}>
                        {anomaly.severity.toUpperCase()}
                      </span>
                      <span className="text-sm text-gray-500">{anomaly.metric}</span>
                    </div>
                    <p className="text-sm text-gray-600 dark:text-gray-400 mt-2">
                      {anomaly.description}
                    </p>
                    <div className="flex items-center gap-4 mt-2 text-xs text-gray-500">
                      <span>Expected: {anomaly.expected_value}</span>
                      <span>Actual: {anomaly.actual_value}</span>
                      <span className="text-red-600">Deviation: {anomaly.deviation_pct.toFixed(1)}%</span>
                    </div>
                  </div>
                  <span className="text-xs text-gray-500">
                    {new Date(anomaly.timestamp).toLocaleString()}
                  </span>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {activeTab === 'peaks' && (
        <div className="space-y-4">
          {peak_predictions.length === 0 ? (
            <div className="text-center py-8 text-gray-500">
              <Activity className="h-12 w-12 mx-auto text-gray-400 mb-2" />
              <p>No significant peaks predicted in the forecast period.</p>
            </div>
          ) : (
            peak_predictions.map((peak, idx) => (
              <div
                key={idx}
                className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20"
              >
                <div className="flex items-start justify-between">
                  <div>
                    <h5 className="font-medium text-gray-900 dark:text-white">
                      {peak.metric} Peak Predicted
                    </h5>
                    <div className="flex items-center gap-4 mt-2 text-sm">
                      <span className="flex items-center gap-1">
                        <Clock className="h-4 w-4 text-blue-500" />
                        {new Date(peak.next_peak_time).toLocaleString()}
                      </span>
                      <span className="flex items-center gap-1">
                        <TrendingUp className="h-4 w-4 text-green-500" />
                        Expected: {peak.predicted_peak_value.toFixed(0)}
                      </span>
                      <span className="text-green-600 font-medium">
                        +{peak.increase_from_current.toFixed(0)}% from now
                      </span>
                    </div>
                  </div>
                </div>
                
                <div className="mt-3 pt-3 border-t border-blue-200 dark:border-blue-800">
                  <h6 className="text-xs font-medium text-gray-700 dark:text-gray-300 mb-2">
                    Preparation Recommendations:
                  </h6>
                  <ul className="space-y-1">
                    {peak.preparation_recommendations.map((rec, ridx) => (
                      <li key={ridx} className="text-xs text-gray-600 dark:text-gray-400 flex items-start gap-2">
                        <CheckCircle2 className="h-3 w-3 text-blue-500 mt-0.5 flex-shrink-0" />
                        {rec}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}


