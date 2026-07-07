import React from 'react';
import { render, screen } from '@testing-library/react';
import App from '../../src/App';

describe('App Component', () => {
    test('renders the dashboard title', () => {
        render(<App />);
        const titleElement = screen.getByText(/Emergency Dashboard/i);
        expect(titleElement).toBeInTheDocument();
    });

    test('renders Current Calls page link', () => {
        render(<App />);
        const currentCallsLink = screen.getByText(/Current Calls/i);
        expect(currentCallsLink).toBeInTheDocument();
    });

    test('renders Previous Calls page link', () => {
        render(<App />);
        const previousCallsLink = screen.getByText(/Previous Calls/i);
        expect(previousCallsLink).toBeInTheDocument();
    });

    test('renders Dispatches page link', () => {
        render(<App />);
        const dispatchesLink = screen.getByText(/Dispatches/i);
        expect(dispatchesLink).toBeInTheDocument();
    });
});