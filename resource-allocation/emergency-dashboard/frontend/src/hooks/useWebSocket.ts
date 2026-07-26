import { useEffect, useRef, useState } from 'react';

// This file is .ts, so untyped parameters are a compile error, not a warning. The socket
// ref also needed a type — and the cleanup closed `socketRef.current` as it stood at
// teardown rather than the socket this effect actually opened, which drops the wrong one
// whenever `url` changes.

const useWebSocket = (url: string) => {
    const [messages, setMessages] = useState<unknown[]>([]);
    const [error, setError] = useState<string | null>(null);
    const socketRef = useRef<WebSocket | null>(null);

    useEffect(() => {
        const socket = new WebSocket(url);
        socketRef.current = socket;

        socket.onopen = () => {
            console.log('WebSocket connection established');
        };

        socket.onmessage = (event: MessageEvent) => {
            const newMessage = JSON.parse(event.data);
            setMessages((prevMessages) => [...prevMessages, newMessage]);
        };

        socket.onerror = () => {
            // The error event carries no message field — reading event.message gave
            // "WebSocket error: undefined" every time.
            setError(`WebSocket error on ${url}`);
        };

        socket.onclose = () => {
            console.log('WebSocket connection closed');
        };

        return () => {
            socket.close();
        };
    }, [url]);

    return { messages, error };
};

export default useWebSocket;
