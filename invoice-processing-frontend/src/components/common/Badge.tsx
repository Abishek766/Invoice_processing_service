import React from 'react';
import { STATUS_CONFIG } from '@utils/constants';
// @ts-ignore
import type { ProcessingStatus } from '@types';

interface BadgeProps {
  status: ProcessingStatus;
  className?: string;
}

export const Badge: React.FC<BadgeProps> = ({ status, className = '' }) => {
  const config = STATUS_CONFIG[status];
  if (!config) return null;

  return (
    <span
      className={`inline-flex items-center px-3 py-1 rounded-full text-sm font-medium ${config.bgColor} ${config.color} ${className}`}
    >
      {config.label}
    </span>
  );
};
