/**
 * Day of year (1-365/366), matching the backend's `dayofyear`/`date` feature.
 * Not to be confused with Date.getDay(), which returns day of WEEK (0-6) -
 * that mixup was feeding a near-meaningless value into the model (see
 * docs/FRONTEND_AUDIT.md #1).
 */
export function getDayOfYear(date: Date = new Date()): number {
    const start = new Date(date.getFullYear(), 0, 0);
    const diff = date.getTime() - start.getTime();
    const oneDay = 1000 * 60 * 60 * 24;
    return Math.floor(diff / oneDay);
}
