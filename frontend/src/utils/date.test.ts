import { describe, it, expect } from 'vitest';
import { getDayOfYear } from './date';

describe('getDayOfYear', () => {
    it('returns 1 for January 1st', () => {
        expect(getDayOfYear(new Date(2024, 0, 1))).toBe(1);
    });

    it('returns 366 for December 31st in a leap year', () => {
        expect(getDayOfYear(new Date(2024, 11, 31))).toBe(366);
    });

    it('returns 365 for December 31st in a non-leap year', () => {
        expect(getDayOfYear(new Date(2023, 11, 31))).toBe(365);
    });

    it('returns 61 for March 1st in a leap year (after Feb 29)', () => {
        expect(getDayOfYear(new Date(2024, 2, 1))).toBe(61);
    });

    it('never returns a day-of-week value (0-6) for a date in the back half of the year', () => {
        // Regression guard for the original bug: new Date().getDay() returns
        // 0-6 (day of week), which was being used where day-of-year (1-365)
        // was required. Any date past day 7 of the year must not collide
        // with that range.
        const day = getDayOfYear(new Date(2024, 9, 15)); // Oct 15
        expect(day).toBeGreaterThan(6);
    });
});
