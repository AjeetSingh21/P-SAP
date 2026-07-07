import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { getCallDetail } from '../services/api';
import './CallDetail.css';

const CallDetail = () => {
    const { id } = useParams();
    const [callDetail, setCallDetail] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);

    useEffect(() => {
        const fetchCallDetail = async () => {
            try {
                const data = await getCallDetail(id);
                setCallDetail(data);
            } catch (err) {
                setError(err.message);
            } finally {
                setLoading(false);
            }
        };

        fetchCallDetail();
    }, [id]);

    if (loading) {
        return <div>Loading...</div>;
    }

    if (error) {
        return <div>Error: {error}</div>;
    }

    return (
        <div className="call-detail">
            <h2>Call Detail</h2>
            <p><strong>Event ID:</strong> {callDetail.eventId}</p>
            <p><strong>Location:</strong> {callDetail.location}</p>
            <p><strong>Injured Count:</strong> {callDetail.injured}</p>
            <p><strong>Death Count:</strong> {callDetail.deaths}</p>
            <p><strong>Fire Involved:</strong> {callDetail.fireInvolved ? 'Yes' : 'No'}</p>
            <p><strong>Vehicle Count:</strong> {callDetail.vehiclesInvolved}</p>
            <p><strong>Timestamp:</strong> {new Date(callDetail.timestamp).toLocaleString()}</p>
        </div>
    );
};

export default CallDetail;