import { useEffect, useCallback, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { themeColorsQueryOptions } from '../api/themeColors';
import { DEFAULT_THEME_COLORS, type ThemeColors } from '../types/theme';
import { applyThemeColors } from '../hooks/useThemeColors';
import { usePlatform } from '@/platform';
import { useTheme } from '../hooks/useTheme';

interface ThemeColorsProviderProps {
  children: React.ReactNode;
  defaults?: Partial<ThemeColors>;
}

export function ThemeColorsProvider({ children, defaults }: ThemeColorsProviderProps) {
  const { data } = useQuery(themeColorsQueryOptions());
  // A configured palette always takes precedence over entry-point defaults.
  const colors = useMemo(() => {
    if (!defaults || (data && 'id' in data && data.id)) return data;
    const palette = { ...DEFAULT_THEME_COLORS, ...data };
    for (const key of Object.keys(defaults) as (keyof ThemeColors)[]) {
      if (palette[key] === DEFAULT_THEME_COLORS[key]) palette[key] = defaults[key] ?? palette[key];
    }
    return palette;
  }, [data, defaults]);

  const { theme: platformTheme, capabilities } = usePlatform();
  const { isDark } = useTheme();

  // Apply colors on mount and when they change
  useEffect(() => {
    applyThemeColors(colors || DEFAULT_THEME_COLORS);
  }, [colors]);

  // Sync Telegram header and bottom bar colors with theme
  const syncTelegramColors = useCallback(() => {
    if (!capabilities.hasThemeSync) return;

    const themeColors = colors || DEFAULT_THEME_COLORS;
    // Use surface color for header/bottom bar to match app UI
    const headerColor = isDark ? themeColors.darkSurface : themeColors.lightSurface;

    platformTheme.setHeaderColor(headerColor);
    platformTheme.setBottomBarColor(headerColor);
  }, [capabilities.hasThemeSync, colors, isDark, platformTheme]);

  // Apply Telegram colors when theme or colors change
  useEffect(() => {
    syncTelegramColors();
  }, [syncTelegramColors]);

  return <>{children}</>;
}
