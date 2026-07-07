import React from 'react';
import { BrowserRouter as Router, Route, Switch } from 'react-router-dom';
import CurrentCalls from './pages/CurrentCalls';
import PreviousCalls from './pages/PreviousCalls';
import Dispatches from './pages/Dispatches';
import CallDetail from './pages/CallDetail';
import './styles/globals.css';

const App: React.FC = () => {
    return (
        <Router>
            <div>
                <h1>Emergency Call Dashboard</h1>
                <Switch>
                    <Route path="/" exact component={CurrentCalls} />
                    <Route path="/previous" component={PreviousCalls} />
                    <Route path="/dispatches" component={Dispatches} />
                    <Route path="/call/:id" component={CallDetail} />
                </Switch>
            </div>
        </Router>
    );
};

export default App;