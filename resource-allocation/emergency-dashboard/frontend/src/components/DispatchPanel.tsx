import React, { useEffect, useState } from 'react';
import {
    fetchCurrentCalls, fetchPreviousCalls, fetchDispatches, EmergencyCall,
} from '../services/api';

const DispatchPanel: React.FC = () => {
    // Untyped useState([]) infers never[], so assigning real calls to it is a type error.
    const [currentCalls, setCurrentCalls] = useState<EmergencyCall[]>([]);
    const [previousCalls, setPreviousCalls] = useState<EmergencyCall[]>([]);
    const [dispatches, setDispatches] = useState<never[]>([]);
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
                    <li key={call.id}>{call.location} - Event ID: {call.eventId}</li>
                ))}
            </ul>
            <h3>Previous Calls</h3>
            <ul>
                {previousCalls.map(call => (
                    <li key={call.id}>{call.location} - Event ID: {call.eventId}</li>
                ))}
            </ul>
            <h3>Dispatches</h3>
            {/* The backend has no dispatch route yet, so this list is always empty —
                saying so beats rendering a silent blank section. */}
            {dispatches.length === 0
                ? <p>No dispatch endpoint yet.</p>
                : <ul>{dispatches.map((d, i) => <li key={i}>{String(d)}</li>)}</ul>}
        </div>
    );
};

export default DispatchPanel;