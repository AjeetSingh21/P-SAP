import React, { useEffect, useState } from 'react';
import { fetchDispatches } from '../services/api';
import DispatchCard from '../components/DispatchCard';

const Dispatches = () => {
    const [dispatches, setDispatches] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);

    useEffect(() => {
        const loadDispatches = async () => {
            try {
                const data = await fetchDispatches();
                setDispatches(data);
            } catch (err) {
                setError(err.message);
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
            <div>
                {dispatches.map(dispatch => (
                    <DispatchCard key={dispatch.eventId} dispatch={dispatch} />
                ))}
            </div>
        </div>
    );
};

export default Dispatches;