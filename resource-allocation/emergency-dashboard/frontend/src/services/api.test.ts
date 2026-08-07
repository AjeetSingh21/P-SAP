/**
 * The API boundary — where the backend's snake_case becomes the components' camelCase.
 *
 * This translation is the single piece of real logic in the frontend, and it exists
 * because of a bug the module's own comments record: "The API speaks snake_case; every
 * component here was written against camelCase (`eventId`, `injuredCount`,
 * `timestamp`)." A silent failure here does not crash anything — it renders a dashboard
 * of blank fields, which is the worst way for an emergency display to be wrong.
 *
 * axios is mocked rather than the module under test, so the mapping itself really runs.
 */
import axios from 'axios';
import {
    fetchCurrentCalls,
    fetchPreviousCalls,
    fetchDispatches,
    getCallDetail,
    createEmergencyCall,
} from './api';

jest.mock('axios');
const mockedAxios = axios as jest.Mocked<typeof axios>;

const apiCall = (over: Record<string, unknown> = {}) => ({
    id: 7,
    event_id: 'EVT-0007',
    location: 'Karol Bagh',
    injured_count: 3,
    death_count: 1,
    fire_involved: true,
    vehicle_count: 2,
    created_at: '2026-08-06T10:00:00Z',
    updated_at: null,
    ...over,
});

beforeEach(() => jest.clearAllMocks());

describe('snake_case -> camelCase at the boundary', () => {
    test('every field the components read is translated', async () => {
        mockedAxios.get.mockResolvedValue({ data: [apiCall()] });

        const [call] = await fetchCurrentCalls();

        expect(call).toEqual({
            id: 7,
            eventId: 'EVT-0007',
            location: 'Karol Bagh',
            injuredCount: 3,
            deathCount: 1,
            fireInvolved: true,
            vehicleCount: 2,
            timestamp: '2026-08-06T10:00:00Z',
        });
        // No snake_case key survives the translation — a component reading `event_id`
        // would render undefined, silently.
        expect(Object.keys(call)).not.toContain('event_id');
    });

    test('nulls are carried through, not coerced', async () => {
        // CallCard distinguishes null (renders "—") from 0 (renders "0"). If the mapping
        // turned null into 0 the dashboard would report zero casualties for a call where
        // nobody recorded any — a fact it does not have.
        mockedAxios.get.mockResolvedValue({
            data: [apiCall({ injured_count: null, death_count: 0 })],
        });

        const [call] = await fetchCurrentCalls();

        expect(call.injuredCount).toBeNull();
        expect(call.deathCount).toBe(0);
    });

    test('timestamp prefers updated_at, and falls back to created_at', async () => {
        mockedAxios.get.mockResolvedValue({
            data: [
                apiCall({ created_at: 'CREATED', updated_at: 'UPDATED' }),
                apiCall({ created_at: 'CREATED', updated_at: null }),
            ],
        });

        const [edited, untouched] = await fetchCurrentCalls();

        expect(edited.timestamp).toBe('UPDATED');
        expect(untouched.timestamp).toBe('CREATED');
    });

    test('a detail fetch is translated the same way as a list item', async () => {
        mockedAxios.get.mockResolvedValue({ data: apiCall() });

        const call = await getCallDetail('EVT-0007');

        expect(call.eventId).toBe('EVT-0007');
        expect(mockedAxios.get).toHaveBeenCalledWith(
            expect.stringContaining('/calls/EVT-0007'),
        );
    });
});

describe('camelCase -> snake_case on the way out', () => {
    test('a created call is posted in the shape the backend schema accepts', async () => {
        mockedAxios.post.mockResolvedValue({ data: apiCall() });

        await createEmergencyCall({ location: 'Rohini', injuredCount: 2, fireInvolved: true });

        const [, payload] = mockedAxios.post.mock.calls[0];
        // The backend rejects camelCase: `location` is the only required field, and
        // injured_count/fire_involved are what its Pydantic schema names.
        expect(payload).toMatchObject({
            location: 'Rohini',
            injured_count: 2,
            fire_involved: true,
        });
        expect(payload).not.toHaveProperty('injuredCount');
    });
});

describe('the two documented shortcuts', () => {
    test('previous calls read the same list as current — the API draws no distinction', async () => {
        // Splitting them client-side would invent a status the server never sets.
        expect(fetchPreviousCalls).toBe(fetchCurrentCalls);
    });

    test('dispatches resolve empty WITHOUT calling the API', async () => {
        // DispatcherService exists in the backend but was never wired to a route. This
        // must not fire a request that 404s and paints an error for a feature that does
        // not exist yet.
        await expect(fetchDispatches()).resolves.toEqual([]);
        expect(mockedAxios.get).not.toHaveBeenCalled();
    });
});
