import React from 'react';

interface CallCardProps {
    callId: string;
    location: string;
    injuredCount: number;
    deathCount: number;
    fireInvolved: boolean;
    vehiclesInvolved: number;
    timestamp: string;
}

const CallCard: React.FC<CallCardProps> = ({
    callId,
    location,
    injuredCount,
    deathCount,
    fireInvolved,
    vehiclesInvolved,
    timestamp,
}) => {
    return (
        <div className="call-card">
            <h3>Call ID: {callId}</h3>
            <p><strong>Location:</strong> {location}</p>
            <p><strong>Injured Count:</strong> {injuredCount}</p>
            <p><strong>Death Count:</strong> {deathCount}</p>
            <p><strong>Fire Involved:</strong> {fireInvolved ? 'Yes' : 'No'}</p>
            <p><strong>Vehicles Involved:</strong> {vehiclesInvolved}</p>
            <p><strong>Timestamp:</strong> {new Date(timestamp).toLocaleString()}</p>
        </div>
    );
};

export default CallCard;