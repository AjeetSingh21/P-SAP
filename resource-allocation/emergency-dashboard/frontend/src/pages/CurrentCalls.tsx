import React, { useEffect, useState } from 'react';
import { fetchCurrentCalls } from '../services/api';
import CallList from '../components/CallList';

const CurrentCalls = () => {
    const [calls, setCalls] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);

    useEffect(() => {
        const getCurrentCalls = async () => {
            try {
                const data = await fetchCurrentCalls();
                setCalls(data);
            } catch (err) {
                setError(err.message);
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