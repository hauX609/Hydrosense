import type {
    PredictionRequest,
    PredictionResponse,
    ModelInfo,
    HealthResponse,
    LiveWeatherResponse,
    HistoricalWeatherResponse,
} from '../types';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
const API_KEY = import.meta.env.VITE_API_KEY || '';

class ApiError extends Error {
    constructor(public status: number, message: string) {
        super(message);
        this.name = 'ApiError';
    }
}

/** Shape of a FastAPI RequestValidationError (422) body. */
interface ValidationErrorBody {
    detail: Array<{ loc: (string | number)[]; msg: string; type: string }>;
}

function extractErrorMessage(body: unknown, fallback: string): string {
    if (body && typeof body === 'object') {
        const record = body as Record<string, unknown>;

        // Pydantic/FastAPI validation errors: { detail: [{ loc, msg, type }] }
        if (Array.isArray(record.detail)) {
            const { detail } = body as ValidationErrorBody;
            return detail
                .map((d) => {
                    const field = d.loc[d.loc.length - 1];
                    return field ? `${field}: ${d.msg}` : d.msg;
                })
                .join('; ');
        }

        // Our own HTTPException wrapper: { error, message, detail }
        if (typeof record.message === 'string') {
            return record.message;
        }

        if (typeof record.detail === 'string') {
            return record.detail;
        }
    }
    return fallback;
}

async function handleResponse<T>(response: Response): Promise<T> {
    if (!response.ok) {
        let message = `HTTP ${response.status}`;
        // A Response body can only be read once, so read it as text first
        // and attempt to parse that - rather than trying .json() and
        // falling back to .text() on failure, which throws a second
        // "body stream already read" error and silently loses the fallback.
        try {
            const text = await response.text();
            if (text) {
                try {
                    message = extractErrorMessage(JSON.parse(text), message);
                } catch {
                    // Not JSON (e.g. slowapi's plain-text 429 body) - use the raw text.
                    message = text;
                }
            }
        } catch {
            // keep the generic HTTP {status} fallback
        }
        throw new ApiError(response.status, message);
    }
    return response.json();
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
    return { 'X-API-Key': API_KEY, ...extra };
}

export async function predictFlood(data: PredictionRequest): Promise<PredictionResponse> {
    const response = await fetch(`${API_BASE_URL}/predict`, {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(data),
    });

    return handleResponse<PredictionResponse>(response);
}

export async function getModelInfo(): Promise<ModelInfo> {
    const response = await fetch(`${API_BASE_URL}/model/info`);
    return handleResponse<ModelInfo>(response);
}

export async function checkHealth(): Promise<HealthResponse> {
    const response = await fetch(`${API_BASE_URL}/health`);
    return handleResponse<HealthResponse>(response);
}

export async function getLiveWeather(lat: number, lon: number): Promise<LiveWeatherResponse> {
    const response = await fetch(
        `${API_BASE_URL}/weather/live?lat=${lat}&lon=${lon}`,
        { headers: authHeaders() },
    );
    return handleResponse<LiveWeatherResponse>(response);
}

export async function getHistoricalWeather(lat: number, lon: number): Promise<HistoricalWeatherResponse> {
    const response = await fetch(
        `${API_BASE_URL}/weather/history?lat=${lat}&lon=${lon}`,
        { headers: authHeaders() },
    );
    return handleResponse<HistoricalWeatherResponse>(response);
}

export { ApiError };
