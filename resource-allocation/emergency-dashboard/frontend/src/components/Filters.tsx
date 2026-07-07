import React from 'react';

interface FilterProps {
    onFilterChange: (filters: { [key: string]: string }) => void;
}

const Filters: React.FC<FilterProps> = ({ onFilterChange }) => {
    const [filters, setFilters] = React.useState({
        status: '',
        dateRange: '',
        eventId: '',
    });

    const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
        const { name, value } = e.target;
        const updatedFilters = { ...filters, [name]: value };
        setFilters(updatedFilters);
        onFilterChange(updatedFilters);
    };

    return (
        <div className="filters">
            <h3>Filters</h3>
            <div>
                <label htmlFor="status">Status:</label>
                <select name="status" id="status" onChange={handleChange}>
                    <option value="">All</option>
                    <option value="active">Active</option>
                    <option value="resolved">Resolved</option>
                </select>
            </div>
            <div>
                <label htmlFor="dateRange">Date Range:</label>
                <input
                    type="date"
                    name="dateRange"
                    id="dateRange"
                    onChange={handleChange}
                />
            </div>
            <div>
                <label htmlFor="eventId">Event ID:</label>
                <input
                    type="text"
                    name="eventId"
                    id="eventId"
                    onChange={handleChange}
                />
            </div>
        </div>
    );
};

export default Filters;