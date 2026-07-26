import React, { useEffect, useState } from 'react';
import { fetchDispatches } from '../services/api';
import DispatchCard from '../components/DispatchCard';

interface Dispatch {
    eventId: string;
    location?: string;
    resources?: string[];
    status?: string;
    timestamp?: string;
}

const Dispatches: React.FC = () => {
    const [dispatches, setDispatches] = useState<Dispatch[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const loadDispatches = async () => {
            try {
                setDispatches(await fetchDispatches());
            } catch (err) {
                // `err` is typed unknown in TS 4.4+, so .message is not reachable on it.
                setError(err instanceof Error ? err.message : 'Could not load dispatches');
            } finally {
                setLoading(false);
            }
        };

        loadDispatches();
    }, []);

    if (loading) {
        return <div>Loading dispatches...</div>;
    }

    if (error) {
        return <div>Error loading dispatches: {error}</div>;
    }

    return (
        <div>
            <h1>Dispatches</h1>
            {/* The backend has no dispatch route yet, so this is always empty for now. */}
            {dispatches.length === 0 ? (
                <p>No dispatch endpoint yet — the backend does not serve dispatches.</p>
            ) : (
                <div>
                    {dispatches.map(dispatch => (
                        <DispatchCard key={dispatch.eventId} dispatch={dispatch} />
                    ))}
                </div>
            )}
        </div>
    );
};

export default Dispatches;
