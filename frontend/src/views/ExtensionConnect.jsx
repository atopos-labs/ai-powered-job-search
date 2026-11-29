import { useState } from 'react';
import { useRequestMutation, useResourceQuery } from '../hooks/useRequests';
import './extension-connect.css';

export default function ExtensionConnect() {
  const requestId = window.location.hash.slice(1);
  const validRequest = window.top === window.self && /^[a-f0-9]{32}$/.test(requestId);
  const endpoint = `/api/extension/connection-requests/${encodeURIComponent(requestId)}`;
  const request = useResourceQuery('Could not open this connection request', endpoint, {
    enabled: validRequest, initialOnlyLoading: true, retainPrevious: false, strictJson: true,
  });
  const [decision, setDecision] = useState(null);
  const { mutate, busy, error } = useRequestMutation();

  function decide(allow) {
    void mutate('Could not respond to this connection request.', `${endpoint}/decision`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'Mission-Control' },
      body: JSON.stringify({ allow }),
    }, { onSuccess: (result) => setDecision(result.status) });
  }

  const approved = decision === 'approved';
  const declined = decision === 'declined';
  const pending = !decision && validRequest && request.data?.status === 'pending' && !request.error;

  return (
    <main className="extension-connect">
      <header className="extension-connect-brand">
        <img src="/favicon.svg" width={32} height={32} alt="" />
        <strong>Job Search</strong>
      </header>
      <h1>{approved ? 'Extension allowed' : declined ? 'Connection declined' : 'Connect Job Search Companion'}</h1>
      {approved ? (
        <p role="status">Return to the job posting and reopen Job Search Companion to finish connecting.</p>
      ) : declined ? (
        <p role="status">You can start a new connection from the extension anytime.</p>
      ) : request.loading ? (
        <p role="status">Checking the request…</p>
      ) : pending ? (
        <>
          <p>Allow Job Search Companion to prepare applications and update job records in this workspace?</p>
          {error && <p role="alert">{error}</p>}
          <div className="extension-connect-actions">
            <button type="button" disabled={busy} onClick={() => decide(false)}>Not now</button>
            <button type="button" className="extension-connect-allow" disabled={busy} onClick={() => decide(true)}>Allow</button>
          </div>
        </>
      ) : (
        <p role="status">{request.error || 'Open Job Search Companion and select Connect to start a new request.'}</p>
      )}
      {!pending && !request.loading && <a href="/">Open Job Search</a>}
    </main>
  );
}
