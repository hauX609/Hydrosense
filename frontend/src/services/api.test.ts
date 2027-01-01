import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { predictFlood, ApiError } from './api';
import type { PredictionRequest } from '../types';

const SAMPLE_REQUEST: PredictionRequest = {
    lat: 23.8103,
    lon: 90.4125,
    date: 180,
    elevation: 10.5,
    slope: 0.5,
    landcover: 11,
    precip_1d: 50,
    precip_3d: 120,
    precip_7d: 200,
    precip_14d: 300,
    dis_last: 1500,
    dis_trend_3: 100,
    dayofyear: 180,
};

function jsonResponse(status: number, body: unknown): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
    });
}

describe('predictFlood error handling', () => {
    beforeEach(() => {
        vi.stubGlobal('fetch', vi.fn());
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('resolves with the prediction on a 200 response', async () => {
        const body = { flood_probability: 0.5, risk_level: 'Medium', is_flood_predicted: true, confidence: 0.4 };
        vi.mocked(fetch).mockResolvedValue(jsonResponse(200, body));

        const result = await predictFlood(SAMPLE_REQUEST);
        expect(result).toEqual(body);
    });

    it('surfaces the real message from a FastAPI validation error (422)', async () => {
        vi.mocked(fetch).mockResolvedValue(
            jsonResponse(422, {
                detail: [
                    { loc: ['body', 'lat'], msg: 'Input should be less than or equal to 90', type: 'less_than_equal' },
                ],
            }),
        );

        await expect(predictFlood(SAMPLE_REQUEST)).rejects.toMatchObject({
            status: 422,
            message: expect.stringContaining('lat'),
        } satisfies Partial<ApiError>);
    });

    it('joins multiple validation errors into one readable message', async () => {
        vi.mocked(fetch).mockResolvedValue(
            jsonResponse(422, {
                detail: [
                    { loc: ['body', 'lat'], msg: 'bad lat', type: 'x' },
                    { loc: ['body', 'precip_7d'], msg: 'bad precip', type: 'y' },
                ],
            }),
        );

        try {
            await predictFlood(SAMPLE_REQUEST);
            expect.unreachable('should have thrown');
        } catch (err) {
            expect(err).toBeInstanceOf(ApiError);
            expect((err as ApiError).message).toContain('lat');
            expect((err as ApiError).message).toContain('precip_7d');
        }
    });

    it('surfaces the message from the backend\'s HTTPException wrapper shape', async () => {
        vi.mocked(fetch).mockResolvedValue(
            jsonResponse(401, { error: 'HTTPException', message: 'Missing or invalid API key', detail: null }),
        );

        await expect(predictFlood(SAMPLE_REQUEST)).rejects.toMatchObject({
            status: 401,
            message: 'Missing or invalid API key',
        });
    });

    it('falls back to raw text for a non-JSON error body (e.g. rate limiter)', async () => {
        vi.mocked(fetch).mockResolvedValue(
            new Response('Rate limit exceeded: 20 per 1 minute', { status: 429 }),
        );

        await expect(predictFlood(SAMPLE_REQUEST)).rejects.toMatchObject({
            status: 429,
            message: expect.stringContaining('Rate limit exceeded'),
        });
    });

    it('falls back to a generic message when the body is empty/unparseable', async () => {
        vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 500 }));

        await expect(predictFlood(SAMPLE_REQUEST)).rejects.toMatchObject({
            status: 500,
            message: 'HTTP 500',
        });
    });
});
