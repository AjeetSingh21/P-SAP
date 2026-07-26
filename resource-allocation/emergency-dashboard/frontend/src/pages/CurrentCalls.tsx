import React, { useEffect, useState } from 'react';
import { fetchCurrentCalls, EmergencyCall } from '../services/api';
import CallList from '../components/CallList';

const CurrentCalls: React.FC = () => {
    // Untyped useState([]) infers never[], so assigning real calls to it is a type error.
    const [calls, setCalls] = useState<EmergencyCall[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const getCurrentCalls = async () => {
            try {
                setCalls(await fetchCurrentCalls());
            } catch (err) {
                setError(err instanceof Error ? err.message : 'Could not reach the API');
            } finally {
                setLoading(false);
            }
        };

        getCurrentCalls();
    }, []);

    if (loading) {
        return <div>Loading current calls...</div>;
    }

    if (error) {
        return <div>Error fetching current calls: {error}</div>;
    }

    return (
        <div>
            <h1>Current Emergency Calls</h1>
            <CallList calls={calls} />
        </div>
    );
};

export default CurrentCalls;
