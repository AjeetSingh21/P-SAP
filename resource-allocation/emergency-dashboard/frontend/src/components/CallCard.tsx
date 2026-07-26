import React from 'react';
import { EmergencyCall } from '../services/api';

// CallList renders this as `<CallCard call={call} />`, but the props were declared as
// seven flat fields, so the two never type-checked against each other. One `call` object
// is the shape the caller actually passes.

interface CallCardProps {
    call: EmergencyCall;
}

const CallCard: React.FC<CallCardProps> = ({ call }) => (
    <div className="card call-card">
        <h3>Call ID: {call.eventId}</h3>
        <p><strong>Location:</strong> {call.location}</p>
        <p><strong>Injured Count:</strong> {call.injuredCount ?? '—'}</p>
        <p><strong>Death Count:</strong> {call.deathCount ?? '—'}</p>
        <p><strong>Fire Involved:</strong> {call.fireInvolved ? 'Yes' : 'No'}</p>
        <p><strong>Vehicles Involved:</strong> {call.vehicleCount ?? '—'}</p>
        <p><strong>Timestamp:</strong> {new Date(call.timestamp).toLocaleString()}</p>
    </div>
);

export default CallCard;
