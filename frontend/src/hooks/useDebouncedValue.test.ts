import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useDebouncedValue } from './useDebouncedValue';

describe('useDebouncedValue', () => {
    beforeEach(() => {
        vi.useFakeTimers();
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it('returns the initial value immediately', () => {
        const { result } = renderHook(() => useDebouncedValue('a', 500));
        expect(result.current).toBe('a');
    });

    it('does not update until the delay has elapsed', () => {
        const { result, rerender } = renderHook(
            ({ value }) => useDebouncedValue(value, 500),
            { initialProps: { value: 'a' } },
        );

        rerender({ value: 'b' });
        expect(result.current).toBe('a');

        act(() => {
            vi.advanceTimersByTime(300);
        });
        expect(result.current).toBe('a');
    });

    it('updates once the delay has fully elapsed', () => {
        const { result, rerender } = renderHook(
            ({ value }) => useDebouncedValue(value, 500),
            { initialProps: { value: 'a' } },
        );

        rerender({ value: 'b' });
        act(() => {
            vi.advanceTimersByTime(500);
        });
        expect(result.current).toBe('b');
    });

    it('resets the timer on rapid successive changes (simulating fast typing)', () => {
        const { result, rerender } = renderHook(
            ({ value }) => useDebouncedValue(value, 500),
            { initialProps: { value: '2' } },
        );

        for (const next of ['23', '23.', '23.8', '23.81']) {
            rerender({ value: next });
            act(() => {
                vi.advanceTimersByTime(200); // less than the 500ms delay
            });
        }

        // Still the very first value - every keystroke reset the timer,
        // so the debounced value never caught up mid-typing.
        expect(result.current).toBe('2');

        act(() => {
            vi.advanceTimersByTime(500);
        });
        expect(result.current).toBe('23.81');
    });
});
