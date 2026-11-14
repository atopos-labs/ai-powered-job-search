import { Component } from 'react';

export default class AppErrorBoundary extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error, info) {
    console.error('Application screen failed to render:', error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <section role="alert" style={{ maxWidth: 600, margin: '4rem auto', padding: '1.5rem', fontFamily: 'system-ui' }}>
        <h1>This screen could not load</h1>
        <p>Try opening the app again.</p>
        <button type="button" onClick={() => this.setState({ failed: false })}>Try again</button>
        <button type="button" style={{ marginLeft: '1rem' }} onClick={() => window.location.reload()}>Reload app</button>
      </section>
    );
  }
}
