# Bangladesh Flood Predictor - Frontend

Beautiful, modern React + TypeScript frontend for AI-powered flood risk prediction.

## 🎨 Features

- **Stunning UI**: Glassmorphism design with vibrant gradients
- **Real-time Predictions**: Instant flood risk assessment
- **Interactive Visualizations**: Animated risk gauge and color-coded results
- **Responsive Design**: Works perfectly on all devices
- **Type-Safe**: Full TypeScript implementation
- **Error Handling**: Graceful error states and user feedback

## 🚀 Quick Start

### Prerequisites

- Node.js 18+ and npm
- Backend API running on `http://localhost:8000` with `API_KEY` configured (see `backend/.env.example`)

### Installation

```bash
# Install dependencies
npm install

# Set VITE_API_KEY to match the backend's API_KEY (see .env.example)
cp .env.example .env

# Start development server
npm run dev
```

The app will be available at `http://localhost:5174`

## 📁 Project Structure

```
src/
├── components/
│   ├── PredictionForm.tsx   # Input form for all 13 features + saved locations
│   ├── ResultCard.tsx       # Prediction results display
│   ├── RiskGauge.tsx        # Animated SVG risk gauge
│   ├── SavedLocations.tsx   # List/load/delete saved locations
│   ├── ComparisonTool.tsx   # Compare flood risk across up to 3 locations
│   └── LoadingSpinner.tsx   # Loading animation
├── services/
│   └── api.ts               # All backend API calls (predictions + weather), auth headers, error parsing
├── hooks/
│   └── useDebouncedValue.ts # Debounce a fast-changing value (used by HistoricalChart)
├── utils/
│   └── date.ts               # getDayOfYear() - do not use Date.getDay() for this, it's day-of-week
├── types/
│   └── index.ts             # TypeScript type definitions
├── App.tsx                  # Main application component
├── App.css                  # App-level styles
├── index.css                # Global styles and design system
└── main.tsx                 # Application entry point
```

## 🎯 Usage

1. **Fill in Location Data**: Enter all 13 required features:
   - Location: Latitude, Longitude, Date, Day of Year
   - Terrain: Elevation, Slope, Land Cover
   - Precipitation: 1-day, 3-day, 7-day, 14-day totals
   - River: Last discharge, 3-day trend

2. **Quick Fill**: Click "Fill Sample Data" for pre-populated values

3. **Predict**: Click "Predict Flood Risk" to get results

4. **View Results**: See flood probability, risk level, and confidence score

## 🎨 Design System

### Colors

- **Primary**: `#0EA5E9` (Sky Blue)
- **Accent**: `#14B8A6` (Teal)
- **Risk Low**: `#10B981` (Green)
- **Risk Medium**: `#F59E0B` (Amber)
- **Risk High**: `#EF4444` (Red)

### Typography

- **Font**: Inter (Google Fonts)
- **Weights**: 400 (regular), 500 (medium), 600 (semibold), 700 (bold)

### Effects

- Glassmorphism with `backdrop-filter: blur(10px)`
- Smooth transitions (300ms ease-in-out)
- Gradient overlays and shadows
- Animated risk indicators

## 🔌 API Integration

The frontend connects to the FastAPI backend at `http://localhost:8000`.
All calls go through `src/services/api.ts` - no component should call
`fetch`/`axios` directly against the backend.

### Endpoints Used

- `POST /predict` - Get flood prediction (requires `X-API-Key`)
- `GET /weather/live` - Live weather/elevation auto-fill (requires `X-API-Key`)
- `GET /weather/history` - 30-day weather trend (requires `X-API-Key`)
- `GET /model/info` - Fetch model metadata
- `GET /health` - Check backend status

### Changing API URL / Key

Set in `.env` (copy from `.env.example`):

```
VITE_API_URL=https://your-backend-url.com
VITE_API_KEY=must-match-the-backend-API_KEY
```

Note: `VITE_API_KEY` ends up in the shipped JS bundle (this is a public SPA,
not a server-to-server client) - it's not a secret from end users, only a
basic gate against casual/automated abuse. The backend's rate limiting is
the real protection (see `backend/app/security.py`).

## 📱 Responsive Design

- **Desktop**: Two-column layout (form | results)
- **Tablet**: Single column, optimized spacing
- **Mobile**: Compact layout, touch-friendly inputs

## 🛠️ Development

### Build for Production

```bash
npm run build
```

Output will be in the `dist/` directory.

### Preview Production Build

```bash
npm run preview
```

### Running Tests

```bash
npm test          # run once
npm run test:watch # watch mode
```

## 🚀 Deployment

### Vercel (Recommended)

```bash
# Install Vercel CLI
npm i -g vercel

# Deploy
vercel
```

### Netlify

1. Connect your GitHub repository
2. Build command: `npm run build`
3. Publish directory: `dist`

### Environment Variables

For production, set:

```
VITE_API_URL=https://your-backend-api.com
```

Then update `api.ts` to use `import.meta.env.VITE_API_URL`.

## 🎯 Key Components

### PredictionForm

- Organized into sections (Location + Saved Locations, Terrain, Precipitation, River)
- Browser-level validation matching the backend's input constraints
- Sample data quick-fill
- Disabled state during loading

### ResultCard

- Dynamic risk level badge
- Color-coded indicators
- Animated entrance
- Detailed metrics display

### RiskGauge

- SVG-based circular gauge
- Animated fill and needle
- Color transitions based on risk level

## 🐛 Troubleshooting

### Backend Connection Error

**Error**: "An unexpected error occurred. Please check if the backend is running."

**Solution**: Ensure the FastAPI backend is running on `http://localhost:8000`. Start it with:

```bash
cd ../backend
uvicorn app.main:app --reload
```

### Port Already in Use

If port 5174 is in use, Vite will automatically try another port. Check the terminal output for the actual URL.

### CORS Errors

The backend is pre-configured to accept requests from `localhost:5173` and `localhost:5174`. If you're using a different port, update the backend's CORS settings in `backend/app/config.py`.

## 📦 Dependencies

See `package.json` for exact pinned versions:
- **react** / **react-dom** - UI library
- **react-router-dom** - routing (Home/Dashboard/Analytics/Safety pages)
- **typescript** - type safety
- **vite** - build tool
- **lucide-react** - icon library
- **leaflet** / **react-leaflet** - interactive map
- **recharts** - charts
- **jspdf** - PDF export (lazy-loaded, see `ResultCard.tsx`)

## 🎨 Customization

### Change Theme Colors

Edit `src/index.css` CSS variables:

```css
:root {
  --primary-blue: #0EA5E9;
  --accent-teal: #14B8A6;
  /* ... */
}
```

### Modify Risk Thresholds

Risk thresholds live only on the backend (`backend/app/config.py`'s
`LOW_RISK_THRESHOLD`/`MEDIUM_RISK_THRESHOLD`) and are returned as
`risk_level` on every prediction. `RiskGauge` colors itself from that value
rather than keeping its own copy, so there's nothing to change on the
frontend to adjust thresholds.

## 📄 License

Part of the Bangladesh Flood Prediction System.

## 🤝 Support

For issues or questions, check the browser console for detailed error messages.
