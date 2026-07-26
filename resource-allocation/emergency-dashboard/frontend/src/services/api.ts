import axios from 'axios';

// docker-compose already sets REACT_APP_API_URL; the fallback matches the port the
// backend's own Dockerfile exposes. Run the backend on another port and set the variable.
const API_BASE_URL =
    process.env.REACT_APP_API_URL || 'http://localhost:8000/api/v1';

// The pages import fetchCurrentCalls / fetchPreviousCalls / fetchDispatches /
// getCallDetail. This module exported getCurrentCalls / getPreviousCalls / getDispatches
// and no detail call at all, so every page failed to compile on a name that was never
// there. The names below are the ones the pages actually ask for, and each is pointed at a
// route the backend really serves — /calls/current, /calls/previous, /dispatches and
// /calls/event-id do not exist in app/api/v1/endpoints.py.

// The API speaks snake_case; every component here was written against camelCase
// (`eventId`, `injuredCount`, `timestamp`). Rather than rename fields across five
// components, the translation happens once, here, at the boundary.
export interface EmergencyCall {
    id: number;
    eventId: string;
    location: string;
    injuredCount: number | null;
    deathCount: number | null;
    fireInvolved: boolean | null;
    vehicleCount: number | null;
    timestamp: string;
}

interface ApiCall {
    id: number;
    event_id: string;
    location: string;
    injured_count: number | null;
    death_count: number | null;
    fire_involved: boolean | null;
    vehicle_count: number | null;
    created_at: string;
    updated_at: string | null;
}

const toCall = (c: ApiCall): EmergencyCall => ({
    id: c.id,
    eventId: c.event_id,
    location: c.location,
    injuredCount: c.injured_count,
    deathCount: c.death_count,
    fireInvolved: c.fire_involved,
    vehicleCount: c.vehicle_count,
    timestamp: c.updated_at ?? c.created_at,
});

export const fetchCurrentCalls = async (): Promise<EmergencyCall[]> => {
    const response = await axios.get<ApiCall[]>(`${API_BASE_URL}/calls/`);
    return response.data.map(toCall);
};

// The API keeps a single list and draws no current/previous distinction. Splitting it in
// the client would invent a status the server never sets, so both read the same list until
// the backend grows a real one.
export const fetchPreviousCalls = fetchCurrentCalls;

export const getCallDetail = async (eventId: string): Promise<EmergencyCall> => {
    const response = await axios.get<ApiCall>(`${API_BASE_URL}/calls/${eventId}`);
    return toCall(response.data);
};

export interface NewCall {
    location: string;
    injuredCount?: number;
    deathCount?: number;
    fireInvolved?: boolean;
    vehicleCount?: number;
}

const toApiPayload = (c: NewCall) => ({
    location: c.location,
    injured_count: c.injuredCount,
    death_count: c.deathCount,
    fire_involved: c.fireInvolved,
    vehicle_count: c.vehicleCount,
});

export const createEmergencyCall = async (callData: NewCall): Promise<EmergencyCall> => {
    const response = await axios.post<ApiCall>(
        `${API_BASE_URL}/calls/`, toApiPayload(callData));
    return toCall(response.data);
};

export const updateEmergencyCall = async (
    eventId: string,
    callData: Partial<NewCall>,
): Promise<EmergencyCall> => {
    const response = await axios.put<ApiCall>(
        `${API_BASE_URL}/calls/${eventId}`, toApiPayload(callData as NewCall));
    return toCall(response.data);
};

export const deleteEmergencyCall = async (eventId: string): Promise<EmergencyCall> => {
    const response = await axios.delete<ApiCall>(`${API_BASE_URL}/calls/${eventId}`);
    return toCall(response.data);
};

// There is no dispatch route. DispatcherService exists in the backend but was never wired
// to one, so this resolves empty rather than calling a URL that 404s and showing an error
// for a feature that does not exist yet.
export const fetchDispatches = async (): Promise<never[]> => [];
