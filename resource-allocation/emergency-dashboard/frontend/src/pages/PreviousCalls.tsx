import React, { useEffect, useState } from 'react';
import { fetchPreviousCalls } from '../services/api';
import CallList from '../components/CallList';

const PreviousCalls: React.FC = () => {
    const [calls, setCalls] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const getPreviousCalls = async () => {
            try {
                const response = await fetchPreviousCalls();
                setCalls(response.data);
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