import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { getCallDetail, EmergencyCall } from '../services/api';
import './CallDetail.css';

// The route is /call/:id and the API keys calls by event_id, so `id` here is the event id.
// The field names below were `injured` / `deaths` / `vehiclesInvolved`, none of which the
// API returns — they rendered blank. They now match the EmergencyCall shape.

const CallDetail: React.FC = () => {
    const { id } = useParams<{ id: string }>();
    const [callDetail, setCallDetail] = useState<EmergencyCall | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        const fetchCallDetail = async () => {
            try {
                setCallDetail(await getCallDetail(id));
            } catch (err) {
                setError(err instanceof Error ? err.message : 'Could not load this call');
            } finally {
                setLoading(false);
            }
        };

        fetchCallDetail();
    }, [id]);

    if (loading) {
        return <div>Loading...</div>;
    }

    if (error || !callDetail) {
        return <div>Error: {error ?? 'Call not found'}</div>;
    }

    return (
        <div className="call-detail">
            <h2>Call Detail</h2>
            <p><strong>Event ID:</strong> {callDetail.eventId}</p>
            <p><strong>Location:</strong> {callDetail.location}</p>
            <p><strong>Injured Count:</strong> {callDetail.injuredCount ?? '—'}</p>
            <p><strong>Death Count:</strong> {callDetail.deathCount ?? '—'}</p>
            <p><strong>Fire Involved:</strong> {callDetail.fireInvolved ? 'Yes' : 'No'}</p>
            <p><strong>Vehicle Count:</strong> {callDetail.vehicleCount ?? '—'}</p>
            <p><strong>Timestamp:</strong> {new Date(callDetail.timestamp).toLocaleString()}</p>
        </div>
    );
};

export default CallDetail;
