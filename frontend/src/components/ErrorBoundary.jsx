import React from "react";

/** Shows the error instead of a blank white page when a component crashes while rendering. */
export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("UI crashed:", error, info?.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div className="card" style={{ margin: this.props.inline ? 0 : 24 }}>
        <h3>{this.props.title || "Something broke on this screen"}</h3>
        <div className="error" style={{ whiteSpace: "pre-wrap" }}>{String(error?.message || error)}</div>
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn primary" onClick={() => this.setState({ error: null })}>Try again</button>
          {!this.props.inline && <button className="btn ghost" onClick={() => window.location.reload()}>Reload page</button>}
        </div>
      </div>
    );
  }
}
