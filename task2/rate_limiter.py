"""Task 2: API Rate Limiter (sliding window).

A request at time t is accepted if fewer than N requests were ACCEPTED
in the window (t - W, t].  The window is OPEN on the left: a request at
exactly t - W is already outside the window.  Rejected requests do not count.
"""

from collections import deque


def _is_accepted(window, t, N, W):
    """Check one request against one client's deque of accepted timestamps.

    If the request is accepted, its timestamp is added to the deque.
    Returns True when accepted, False when rejected.
    """
    # Remove timestamps that are no longer inside (t - W, t].
    # Oldest is at the left. "<= t - W" because the left end is exclusive.
    while window and window[0] <= t - W:
        window.popleft()

    if len(window) < N:
        window.append(t)  # accepted requests count towards the limit
        return True
    return False  # rejected: we do NOT append it


def rejected(timestamps, N, W):
    """Part A: return the indices of rejected requests (one client)."""
    result = []
    window = deque()  # accepted timestamps still inside the window
    for index, t in enumerate(timestamps):
        if not _is_accepted(window, t, N, W):
            result.append(index)
    return result


def rejected_per_client(requests, N, W):
    """Part B: requests is a list of (client_id, timestamp).

    Every client gets its own deque, so the limit is per client.
    """
    result = []
    windows = {}  # client_id -> deque of accepted timestamps
    for index, (client, t) in enumerate(requests):
        if client not in windows:
            windows[client] = deque()
        if not _is_accepted(windows[client], t, N, W):
            result.append(index)
    return result
