import React, { useEffect, useState } from 'react';
import { fetchCurrentCalls, EmergencyCall } from '../services/api';
import CallCard from './CallCard';

// Both pages render this as `<CallList calls={...} />` while it declared no props and
// fetched its own list — so the pages fetched once, the list fetched again, and the prop
// was silently dropped. `calls` is now accepted; passing nothing keeps the self-fetching
// behaviour for any caller that wants it.

interface CallListProps {
    calls?: EmergencyCall[];
}

const CallList: React.FC<CallListProps> = ({ calls: providedCalls }) => {
    // Untyped useState([]) infers never[], so assigning real calls to it is a type error.
    const [calls, setCalls] = useState<EmergencyCall[]>([]);
    const [loading, setLoading] = useState(providedCalls === undefined);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (providedCalls !== undefined) return;

        const loadCalls = async () => {
            try {
                // fetchCurrentCalls already unwraps the axios response.
                setCalls(await fetchCurrentCalls());
            } catch (err) {
                setError('Failed to load calls');
            } finally {
                setLoading(false);
            }
        };

        loadCalls();
    }, [providedCalls]);

    const shown = providedCalls ?? calls;

    if (loading) {
        return <div>Loading calls...</div>;
    }

    if (error) {
        return <div>{error}</div>;
    }

    if (shown.length === 0) {
        return <div>No calls logged yet.</div>;
    }

    return (
        <div>
            <h2>Emergency Calls</h2>
            <div>
                {shown.map(call => (
                    <CallCard key={call.eventId} call={call} />
                ))}
            </div>
        </div>
    );
};

export default CallList;
