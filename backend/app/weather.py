import httpx
from datetime import datetime, timedelta
from typing import Dict, Any

REQUEST_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class WeatherServiceError(Exception):
    """Raised when the upstream weather provider fails or returns unusable data."""


class WeatherService:
    BASE_URL = "https://api.open-meteo.com/v1"

    async def get_live_weather(self, lat: float, lon: float) -> Dict[str, Any]:
        """
        Fetch live weather data for prediction form auto-fill.
        Calculates precipitation totals for 1, 3, 7, and 14 days.

        NOTE: slope, landcover, dis_last and dis_trend_3 are NOT available
        from Open-Meteo and are returned here as fixed placeholders - they
        do not vary by location. This is a known limitation (see
        docs/BACKEND_AUDIT.md #5): roughly a third of the model's feature
        importance is fed a constant in this auto-fill path.
        """
        end_date = datetime.now().date()
        start_date = end_date - timedelta(days=14)

        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": "precipitation_sum",
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "timezone": "auto",
        }

        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                weather_response = await client.get(f"{self.BASE_URL}/forecast", params=params)
                weather_response.raise_for_status()
                weather_data = weather_response.json()

                elevation_response = await client.get(
                    f"{self.BASE_URL}/elevation",
                    params={"latitude": lat, "longitude": lon},
                )
                elevation_response.raise_for_status()
                elevation_data = elevation_response.json()
        except httpx.TimeoutException as e:
            raise WeatherServiceError("Weather provider timed out") from e
        except httpx.HTTPError as e:
            raise WeatherServiceError(f"Weather provider request failed: {e}") from e

        daily_precip = weather_data.get("daily", {}).get("precipitation_sum", [])
        daily_precip = list(reversed(daily_precip))

        elevation_values = elevation_data.get("elevation") or [0]
        elevation = elevation_values[0] if elevation_values else 0

        return {
            "elevation": elevation,
            "precip_1d": sum(daily_precip[:1]),
            "precip_3d": sum(daily_precip[:3]),
            "precip_7d": sum(daily_precip[:7]),
            "precip_14d": sum(daily_precip[:14]),
            # Placeholders - see docstring above.
            "slope": 0.5,
            "landcover": 11,
            "dis_last": 1500.0,
            "dis_trend_3": 50.0,
        }

    async def get_historical_weather(self, lat: float, lon: float) -> Dict[str, Any]:
        """
        Fetch historical weather data for trends chart.
        Gets last 30 days of precipitation and max temperature.
        """
        end_date = datetime.now().date()
        start_date = end_date - timedelta(days=30)

        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": ["precipitation_sum", "temperature_2m_max"],
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "timezone": "auto",
        }

        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.get(f"{self.BASE_URL}/forecast", params=params)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as e:
            raise WeatherServiceError("Weather provider timed out") from e
        except httpx.HTTPError as e:
            raise WeatherServiceError(f"Weather provider request failed: {e}") from e

        return {
            "dates": data.get("daily", {}).get("time", []),
            "precipitation": data.get("daily", {}).get("precipitation_sum", []),
            "temperature": data.get("daily", {}).get("temperature_2m_max", []),
        }


weather_service = WeatherService()
