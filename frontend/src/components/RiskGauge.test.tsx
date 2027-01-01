import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import RiskGauge from './RiskGauge';

describe('RiskGauge', () => {
    it('renders the probability as a rounded percentage', async () => {
        // The gauge animates from 0 to the real value via a 100ms timeout,
        // so the percentage text appears slightly after the initial render.
        render(<RiskGauge probability={0.756} riskLevel="High" />);
        expect(await screen.findByText('76%')).toBeInTheDocument();
    });

    it('colors the gauge from the riskLevel prop, not from its own threshold copy', () => {
        // Regression test for docs/FRONTEND_AUDIT.md #7: riskLevel is the
        // source of truth (computed by the backend), not a second 0.3/0.6
        // threshold recomputed here from probability alone. A deliberately
        // inconsistent pairing (low probability, High riskLevel) should
        // still render as High-risk colored.
        const { container } = render(<RiskGauge probability={0.05} riskLevel="High" />);
        const coloredArc = container.querySelectorAll('path')[1];
        expect(coloredArc).toHaveAttribute('stroke', 'var(--risk-high)');
    });

    it.each([
        ['Low', 'var(--risk-low)'],
        ['Medium', 'var(--risk-medium)'],
        ['High', 'var(--risk-high)'],
    ] as const)('maps riskLevel=%s to %s', (riskLevel, expectedColor) => {
        const { container } = render(<RiskGauge probability={0.5} riskLevel={riskLevel} />);
        const coloredArc = container.querySelectorAll('path')[1];
        expect(coloredArc).toHaveAttribute('stroke', expectedColor);
    });
});
