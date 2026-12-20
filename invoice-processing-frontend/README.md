# Invoice Processing Frontend

A modern React + TypeScript frontend for the Invoice Processing System, featuring real-time SSE streaming, file uploads, and comprehensive dashboard views.

## Tech Stack

- **React 18** - UI library
- **TypeScript** - Type safety
- **Vite** - Fast build tool
- **Tailwind CSS** - Styling
- **React Router** - Navigation
- **Axios** - HTTP client
- **Lucide React** - Icons
- **React Hook Form** - Form management
- **Zod** - Schema validation

## Project Structure

```
src/
├── components/
│   ├── common/           # Reusable UI components (Button, Card, Modal, etc.)
│   └── layout/           # Layout components (Header, Sidebar, Layout)
├── pages/
│   ├── Dashboard.tsx     # Main dashboard with stats and recent invoices
│   ├── Upload.tsx        # File upload with real-time SSE processing
│   ├── ProcessingDetails.tsx  # Detailed invoice view with validation results
│   └── NotFound.tsx
├── hooks/
│   └── useSSE.ts         # Server-Sent Events integration hook
├── api/
│   ├── client.ts         # Axios client setup
│   └── processingApi.ts  # API endpoints
├── types/
│   └── index.ts          # TypeScript interfaces
├── utils/
│   ├── constants.ts      # App constants
│   └── formatters.ts     # Text formatting utilities
├── App.tsx               # Main router setup
├── main.tsx              # Entry point
└── index.css             # Global Tailwind styles
```

## Setup

### Prerequisites

- Node.js 18+
- npm or yarn

### Installation

```bash
npm install
```

### Environment Setup

```bash
cp .env.example .env.local
```

Edit `.env.local` to configure the API base URL:
```
VITE_API_BASE_URL=http://localhost:8000
```

### Development

```bash
npm run dev
```

The app will be available at `http://localhost:5173`

### Build

```bash
npm run build
```

### Preview Production Build

```bash
npm run preview
```

## Features

### Dashboard
- **Statistics** - View total invoices, pending reviews, successful/failed processing
- **Recent Invoices** - See latest uploaded invoices with status
- **Quick Stats** - Color-coded metrics for at-a-glance overview

### Upload Page
- **Drag & Drop** - Drop invoices directly or click to browse
- **File Validation** - Accepts PDF, JPEG, PNG, TIFF (max 10MB)
- **Real-time Streaming** - Live processing updates via SSE
- **Progress Tracking** - See each validation stage as it completes

### Invoice Details
- **Extracted Data** - View all extracted fields from invoice
- **Validation Results** - See detailed results for each validation stage
- **Raw Data View** - Toggle between formatted and raw JSON view
- **Review Actions** - Approve or reject invoices (when pending review)

## API Integration

The frontend integrates with the FastAPI backend:

- `POST /processing_invoice` - Upload and process invoice
- `GET /processing_invoice` - Get processing requests
- `GET /dashboard/stats` - Dashboard statistics
- `GET /invoices/{id}` - Invoice details with validation results

SSE streaming is used for real-time processing updates:
- Receives stage completion events
- Updates UI with live progress
- Shows estimated time for each stage

## Component Hierarchy

```
App
└── BrowserRouter
    ├── Route: /
    ├── Route: /dashboard
    │   └── Layout
    │       └── Dashboard
    ├── Route: /upload
    │   └── Layout
    │       └── Upload
    ├── Route: /invoices/:id
    │   └── Layout
    │       └── ProcessingDetails
    └── Route: *
        └── NotFound
```

## Available Scripts

- `npm run dev` - Start development server
- `npm run build` - Build for production
- `npm run preview` - Preview production build
- `npm run lint` - Run ESLint
- `npm run type-check` - Type check with TypeScript

## Styling

The app uses Tailwind CSS with custom component classes:

- `.btn-primary`, `.btn-secondary`, `.btn-danger` - Button variants
- `.card-base`, `.card-hover` - Card styles
- `.input-base` - Form input styling
- `.container-main` - Main content container

Extend in `src/index.css` as needed.

## Error Handling

- API errors are caught and displayed in Alert components
- SSE connection errors are logged to console
- Form validation errors are shown inline
- Network errors fallback to mock data where applicable

## Performance Optimizations

- **Code Splitting** - React Router lazy loading ready
- **Memoization** - Components wrapped with React.memo where appropriate
- **Tailwind Purging** - Only production CSS is included
- **Image Optimization** - Icons from Lucide React (SVG)

## Browser Support

- Chrome/Edge: Latest 2 versions
- Firefox: Latest 2 versions
- Safari: Latest 2 versions

## Contributing

1. Keep components small and focused
2. Use TypeScript for all new code
3. Follow the established folder structure
4. Test API changes with mock data first
5. Update types in `src/types/index.ts` when adding new data

## License

Proprietary - Invoice Processing System
