/*
 * Copyright TESAIoT Platform contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Origin: TESAIoT Secure IoT Platform (relicensed subset for the Community Edition).
 */

import React, { useEffect, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts';
import { tesaApi } from '@/services/api/tesaApi';
import { useAuth } from '@/hooks/useAuth';

interface DeviceActivityChartProps {
  className?: string;
}

export const DeviceActivityChart: React.FC<DeviceActivityChartProps> = ({ className }) => {
  const { user } = useAuth();
  const [data, setData] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadActivityData();
    
    // Refresh data every 60 seconds
    const interval = setInterval(loadActivityData, 60000);
    return () => clearInterval(interval);
  }, [user]);

  const loadActivityData = async () => {
    try {
      setError(null);
      
      // Fetch real telemetry data from the dashboard stats endpoint
      const response = await tesaApi.get('/dashboard/stats');
      
      if (response.data?.data) {
        // Try to get hourly telemetry data if available
        let hourlyData = [];
        
        // If we have real-time telemetry endpoint, use it
        try {
          const telemetryResponse = await tesaApi.get('/dashboard/analytics', {
            params: { period: '24h', metric: 'device_activity' }
          });
          
          if (telemetryResponse.data?.data?.hourly_activity) {
            hourlyData = telemetryResponse.data.data.hourly_activity;
          }
        } catch (err) {
          console.warn('Hourly telemetry not available');
        }
        
        // no hourly data means an empty chart: nothing is made up to fill it
        setData(hourlyData);
      } else {
        throw new Error('No data received from API');
      }
    } catch (error) {
      console.error('Failed to load activity data:', error);
      setError('Failed to load device activity data');
      
      // Fallback to empty data
      setData([]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Device Activity (24h)</CardTitle>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="h-[300px] flex items-center justify-center text-gray-500">
            Loading chart data...
          </div>
        ) : error ? (
          <div className="h-[300px] flex items-center justify-center text-red-500">
            {error}
          </div>
        ) : data.length === 0 ? (
          <div className="h-[300px] flex items-center justify-center text-gray-500">
            No activity data available
          </div>
        ) : (
          <ResponsiveContainer width="100%" height={300}>
            <AreaChart data={data}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="time" />
              <YAxis />
              <Tooltip />
              <Area
                type="monotone"
                dataKey="active"
                stackId="1"
                stroke="#8b5cf6"
                fill="#8b5cf6"
                fillOpacity={0.6}
                name="Active Devices"
              />
              <Area
                type="monotone"
                dataKey="total"
                stackId="2"
                stroke="#e5e7eb"
                fill="#e5e7eb"
                fillOpacity={0.6}
                name="Total Devices"
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </CardContent>
    </Card>
  );
};