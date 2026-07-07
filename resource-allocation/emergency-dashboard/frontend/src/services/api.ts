import axios from 'axios';

const API_BASE_URL = 'http://localhost:8000/api/v1'; // Adjust the base URL as needed

// Function to get current emergency calls
export const getCurrentCalls = async () => {
    try {
        const response = await axios.get(`${API_BASE_URL}/calls/current`);
        return response.data;
    } catch (error) {
        console.error('Error fetching current calls:', error);
        throw error;
    }
};

// Function to get previous emergency calls
export const getPreviousCalls = async () => {
    try {
        const response = await axios.get(`${API_BASE_URL}/calls/previous`);
        return response.data;
    } catch (error) {
        console.error('Error fetching previous calls:', error);
        throw error;
    }
};

// Function to get dispatched resources
export const getDispatches = async () => {
    try {
        const response = await axios.get(`${API_BASE_URL}/dispatches`);
        return response.data;
    } catch (error) {
        console.error('Error fetching dispatches:', error);
        throw error;
    }
};

// Function to create a new emergency call
export const createEmergencyCall = async (callData) => {
    try {
        const response = await axios.post(`${API_BASE_URL}/calls`, callData);
        return response.data;
    } catch (error) {
        console.error('Error creating emergency call:', error);
        throw error;
    }
};

// Function to get a unique event ID for a new call
export const getUniqueEventId = async () => {
    try {
        const response = await axios.get(`${API_BASE_URL}/calls/event-id`);
        return response.data;
    } catch (error) {
        console.error('Error fetching unique event ID:', error);
        throw error;
    }
};