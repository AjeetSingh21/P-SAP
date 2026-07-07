import React, { useEffect, useState } from 'react';
import { fetchCurrentCalls } from '../services/api';
import CallCard from './CallCard';

const CallList: React.FC = () => {
    const [calls, setCalls] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const loadCalls = async () => {
            try {
                const response = await fetchCurrentCalls();
                setCalls(response.data);
            } catch (err) {
                setError('Failed to load calls');
            } finally {
                setLoading(false);
            }
        };

        loadCalls();
    }, []);

    if (loading) {
        return <div>Loading calls...</div>;
    }

    if (error) {
        return <div>{error}</div>;
    }

    return (
        <div>
            <h2>Emergency Calls</h2>
            <div>
                {calls.map(call => (
                    <CallCard key={call.eventId} call={call} />
                ))}
            </div>
        </div>
    );
};

export default CallList;