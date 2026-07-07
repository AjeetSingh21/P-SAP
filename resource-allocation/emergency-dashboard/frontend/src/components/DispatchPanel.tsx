import React, { useEffect, useState } from 'react';
import { fetchCurrentCalls, fetchPreviousCalls, fetchDispatches } from '../services/api';

const DispatchPanel: React.FC = () => {
    const [currentCalls, setCurrentCalls] = useState([]);
    const [previousCalls, setPreviousCalls] = useState([]);
    const [dispatches, setDispatches] = useState([]);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        const loadData = async () => {
            try {
                const current = await fetchCurrentCalls();
                const previous = await fetchPreviousCalls();
                const dispatched = await fetchDispatches();

                setCurrentCalls(current);
                setPreviousCalls(previous);
                setDispatches(dispatched);
            } catch (error) {
                console.error("Error fetching data:", error);
            } finally {
                setLoading(false);
            }
        };

        loadData();
    }, []);

    if (loading) {
        return <div>Loading...</div>;
    }

    return (
        <div>
            <h2>Dispatch Panel</h2>
            <h3>Current Calls</h3>
            <ul>
                {currentCalls.map(call => (
                    <li key={call.id}>{call.description} - Event ID: {call.eventId}</li>
                ))}
            </ul>
            <h3>Previous Calls</h3>
            <ul>
                {previousCalls.map(call => (
                    <li key={call.id}>{call.description} - Event ID: {call.eventId}</li>
                ))}
            </ul>
            <h3>Dispatches</h3>
            <ul>
                {dispatches.map(dispatch => (
                    <li key={dispatch.id}>{dispatch.resourceType} - Units: {dispatch.units}</li>
                ))}
            </ul>
        </div>
    );
};

export default DispatchPanel;