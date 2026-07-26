import React, { useEffect, useState } from 'react';
import { fetchPreviousCalls, EmergencyCall } from '../services/api';
import CallList from '../components/CallList';

const PreviousCalls: React.FC = () => {
    // Untyped useState([]) infers never[], so assigning real calls to it is a type error.
    const [calls, setCalls] = useState<EmergencyCall[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const getPreviousCalls = async () => {
            try {
                // fetchPreviousCalls already unwraps the axios response.
                setCalls(await fetchPreviousCalls());
            } catch (err) {
                setError('Failed to fetch previous calls.');
            } finally {
                setLoading(false);
            }
        };

        getPreviousCalls();
    }, []);

    if (loading) {
        return <div>Loading previous calls...</div>;
    }

    if (error) {
        return <div>{error}</div>;
    }

    return (
        <div>
            <h1>Previous Emergency Calls</h1>
            <CallList calls={calls} />
        </div>
    );
};

export default PreviousCalls;