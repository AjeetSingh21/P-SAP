import React from 'react';

// pages/Dispatches.tsx imported this component but it was never committed, so the build
// could not resolve it. Shape follows the `dispatch` object that page maps over, and the
// markup follows CallCard.tsx so the two read the same.

interface Dispatch {
    eventId: string;
    location?: string;
    resources?: string[];
    status?: string;
    timestamp?: string;
}

interface DispatchCardProps {
    dispatch: Dispatch;
}

const DispatchCard: React.FC<DispatchCardProps> = ({ dispatch }) => {
    const { eventId, location, resources, status, timestamp } = dispatch;

    return (
        <div className="card dispatch-card">
            <h3>Dispatch: {eventId}</h3>
            {location && <p><strong>Location:</strong> {location}</p>}
            <p><strong>Status:</strong> {status ?? 'unknown'}</p>
            <p>
                <strong>Resources:</strong>{' '}
                {resources && resources.length > 0 ? resources.join(', ') : 'none assigned'}
            </p>
            {timestamp && (
                <p><strong>Timestamp:</strong> {new Date(timestamp).toLocaleString()}</p>
            )}
        </div>
    );
};

export default DispatchCard;
