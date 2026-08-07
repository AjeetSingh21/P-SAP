/**
 * The dashboard shell, and the page it routes to at "/".
 *
 * THIS REPLACES tests/frontend/App.test.tsx, WHICH COULD NEVER HAVE RUN.
 * That file failed four separate ways, and each one alone was fatal:
 *
 *   1. it sat outside src/, where react-scripts' testMatch never looks, so
 *      `npm test` reported "No tests found" and exited 1;
 *   2. it imported `../../src/App`, a path that does not exist — the app is
 *      under frontend/src/;
 *   3. it called `toBeInTheDocument()` and rendered with @testing-library/react,
 *      neither of which was a dependency;
 *   4. underneath all that it asserted a navigation UI App.tsx does not render —
 *      three page links that are nowhere in the component — and matched the
 *      heading against /Emergency Dashboard/i, which does not match the heading
 *      it actually renders, "Emergency Call Dashboard".
 *
 * Same class of defect as tests/backend/test_calls.py, replaced in 7451193 for
 * the same reason: a test that cannot run appears in the tree as coverage that
 * does not exist. Every assertion below was written against the current source
 * and verified to fail when that source is changed.
 */
import React from 'react';
import { render, screen } from '@testing-library/react';
import App from './App';
import { EmergencyCall } from './services/api';

// The page fetches on mount. Mocking the API boundary — rather than axios — keeps
// this a test of the COMPONENTS; the translation axios feeds them is tested
// separately in services/api.test.ts, where it belongs.
jest.mock('./services/api', () => ({
    __esModule: true,
    fetchCurrentCalls: jest.fn(),
    fetchPreviousCalls: jest.fn(),
    fetchDispatches: jest.fn(),
    getCallDetail: jest.fn(),
}));

// eslint-disable-next-line @typescript-eslint/no-var-requires
const api = require('./services/api');

const call = (over: Partial<EmergencyCall> = {}): EmergencyCall => ({
    id: 1,
    eventId: 'EVT-0001',
    location: 'Connaught Place',
    injuredCount: 2,
    deathCount: 0,
    fireInvolved: false,
    vehicleCount: 1,
    timestamp: '2026-08-06T10:00:00Z',
    ...over,
});

beforeEach(() => {
    jest.clearAllMocks();
    api.fetchCurrentCalls.mockResolvedValue([]);
});

// The heading lives in App, outside the <Switch>, so it renders synchronously — before
// the page below it has finished fetching. A test that asserts only the heading is
// therefore over the moment it starts, and the fetch then resolves into a tree being torn
// down, which React reports as an act(...) warning. Waiting for the page to settle is
// what keeps the state update inside the test that caused it.
const settled = () => screen.findByText(/no calls logged yet/i);

describe('App shell', () => {
    test('renders the dashboard heading', async () => {
        render(<App />);
        // The exact heading. The old test looked for "Emergency Dashboard", which is
        // not a substring of this — the word "Call" sits in the middle.
        expect(
            screen.getByRole('heading', { name: 'Emergency Call Dashboard' }),
        ).toBeInTheDocument();
        await settled();
    });

    test('routes "/" to the current-calls page', async () => {
        render(<App />);
        expect(
            await screen.findByRole('heading', { name: 'Current Emergency Calls' }),
        ).toBeInTheDocument();
        await settled();
    });
});

describe('Current calls page', () => {
    test('shows a loading state before the API answers', async () => {
        // A promise this test controls, rather than one that never settles. A pending
        // fetch left dangling at teardown resolves into an unmounted tree and React
        // reports it as an act(...) warning — noise that makes a clean suite look broken.
        // Hold it open, assert, then release it and let the component finish.
        let release: (calls: EmergencyCall[]) => void = () => {};
        api.fetchCurrentCalls.mockReturnValue(
            new Promise<EmergencyCall[]>(resolve => {
                release = resolve;
            }),
        );

        render(<App />);
        expect(screen.getByText(/loading current calls/i)).toBeInTheDocument();

        release([]);
        expect(await screen.findByText(/no calls logged yet/i)).toBeInTheDocument();
    });

    test('renders each call the API returns', async () => {
        api.fetchCurrentCalls.mockResolvedValue([
            call({ eventId: 'EVT-0001', location: 'Connaught Place' }),
            call({ id: 2, eventId: 'EVT-0002', location: 'Karol Bagh' }),
        ]);
        render(<App />);

        expect(await screen.findByText(/EVT-0001/)).toBeInTheDocument();
        expect(screen.getByText(/EVT-0002/)).toBeInTheDocument();
        expect(screen.getByText('Connaught Place')).toBeInTheDocument();
        expect(screen.getByText('Karol Bagh')).toBeInTheDocument();
    });

    test('says so plainly when there are no calls, rather than rendering nothing', async () => {
        api.fetchCurrentCalls.mockResolvedValue([]);
        render(<App />);
        expect(await screen.findByText(/no calls logged yet/i)).toBeInTheDocument();
    });

    test('surfaces an API failure instead of crashing', async () => {
        // The backend being down is the ordinary case for this page — the dashboard is
        // routinely opened before uvicorn is started. It must render the reason.
        api.fetchCurrentCalls.mockRejectedValue(new Error('Network Error'));
        render(<App />);

        expect(await screen.findByText(/error fetching current calls/i)).toBeInTheDocument();
        expect(screen.getByText(/network error/i)).toBeInTheDocument();
    });

    test('a null casualty count renders as a dash, not as "null" or a blank', async () => {
        // `injuredCount ?? '—'` in CallCard. A blank cell and a genuine zero are
        // different facts on an emergency dashboard, and 0 must not print as a dash.
        api.fetchCurrentCalls.mockResolvedValue([
            call({ injuredCount: null, deathCount: 0 }),
        ]);
        render(<App />);

        await screen.findByText(/EVT-0001/);
        const injured = screen.getByText('Injured Count:').parentElement;
        const deaths = screen.getByText('Death Count:').parentElement;
        expect(injured).toHaveTextContent('Injured Count: —');
        expect(deaths).toHaveTextContent('Death Count: 0');
    });
});
