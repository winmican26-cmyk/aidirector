'use client';

interface MetricStatProps {
  label: string;
  value: string | number;
  color?: string;
  tone?: 'info' | 'success' | 'warning' | 'error';
  icon?: React.ReactNode;
}

const toneClassMap = {
  info: 'text-sky-400',
  success: 'text-emerald-400',
  warning: 'text-amber-400',
  error: 'text-rose-400',
};

export default function MetricStat({ label, value, color, tone, icon }: MetricStatProps) {
  const resolvedColorClass = color || (tone ? toneClassMap[tone] : '');

  return (
    <div className="flex flex-col items-center p-3 bg-[#12121a] rounded-lg border border-[#2a2a3a]">
      {icon && <div className="mb-1.5 text-[#606078]">{icon}</div>}
      <div className={`metric-value ${resolvedColorClass}`}>{value}</div>
      <div className="metric-label mt-1">{label}</div>
    </div>
  );
}
