(() => {
  const openButton = document.getElementById('customerMessagesOpen');
  const overlay = document.getElementById('customerMessagesOverlay');
  if (!openButton || !overlay) return;

  const dialog = overlay.querySelector('.customer_messages_dialog');
  const closeButton = document.getElementById('customerMessagesClose');
  const refreshButton = document.getElementById('customerMessagesRefresh');
  const list = document.getElementById('customerMessagesList');
  const threadHead = document.getElementById('customerMessagesThreadHead');
  const threadContent = document.getElementById('customerMessagesThreadContent');
  const composer = document.getElementById('customerMessagesComposer');
  const input = document.getElementById('customerMessagesInput');
  const sendButton = document.getElementById('customerMessagesSend');
  const status = document.getElementById('customerMessagesStatus');
  const badge = document.getElementById('customerMessagesBadge');
  const canReply = dialog.dataset.canReply === 'true';
  let selectedConversationId = null;
  let refreshTimer = null;
  let badgeTimer = null;

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (character) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  }

  function formatDate(value) {
    if (!value) return '';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString();
  }

  async function requestJson(url, options = {}) {
    const response = await fetch(url, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
      ...options,
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.message || `Request failed (${response.status}).`);
    return body;
  }

  function setStatus(message, isError = false) {
    status.textContent = message;
    status.classList.toggle('is_error', isError);
  }

  function updateBadge(count) {
    if (!badge) return;
    const unread = Math.max(0, Number(count) || 0);
    badge.textContent = unread > 9 ? '9+' : String(unread);
    badge.hidden = unread === 0;
    openButton.setAttribute(
      'aria-label',
      unread ? `${unread} unread tenant conversation${unread === 1 ? '' : 's'}` : 'Open customer messages'
    );
  }

  async function refreshBadge() {
    try {
      const data = await requestJson('/api/messages/inbox?limit=100');
      updateBadge(data.unread_count || 0);
    } catch (error) {
      // Preserve the last known badge if a background refresh is temporarily unavailable.
      console.warn('Tenant message badge refresh failed:', error);
    }
  }

  function renderList(items) {
    if (!items.length) {
      list.innerHTML = '<p class="customer_messages_state">No tenant conversations yet.</p>';
      return;
    }
    list.innerHTML = items.map((item) => `
      <button class="customer_message_row${String(item.conversation_id) === String(selectedConversationId) ? ' is_selected' : ''}${item.unread ? ' is_unread' : ''}" type="button" data-conversation-id="${escapeHtml(item.conversation_id)}">
        <span class="customer_message_avatar" aria-hidden="true"><i class="fa-regular fa-user"></i></span>
        <span class="customer_message_row_body">
          <strong>${escapeHtml(item.customer_name || 'Tenant')}</strong>
          <small>${escapeHtml(item.property_name || item.business_name)}${item.unit_number ? ` · Unit ${escapeHtml(item.unit_number)}` : ''}</small>
          <span>${escapeHtml(item.last_message || 'No messages yet')}</span>
        </span>
        <time>${escapeHtml(formatDate(item.last_message_at || item.updated_at))}</time>
      </button>`).join('');
  }

  function renderThread(data) {
    const conversation = data.conversation;
    threadHead.innerHTML = `<strong>${escapeHtml(conversation.customer_name || 'Tenant')}</strong><span>${escapeHtml(conversation.property_name || conversation.business_name)}${conversation.unit_number ? ` · Unit ${escapeHtml(conversation.unit_number)}` : ''}</span>`;
    if (!data.items.length) {
      threadContent.innerHTML = '<p class="customer_messages_state">Send a reply to start the conversation.</p>';
    } else {
      threadContent.innerHTML = data.items.map((message) => `
        <article class="customer_message_bubble${message.sender_is_customer ? ' from_customer' : ' from_staff'}">
          <p>${escapeHtml(message.body)}</p>
          <time>${escapeHtml(formatDate(message.created_at))}</time>
        </article>`).join('');
      threadContent.scrollTop = threadContent.scrollHeight;
    }
    composer.hidden = !canReply;
  }

  async function loadConversation(conversationId) {
    selectedConversationId = conversationId;
    list.querySelectorAll('.customer_message_row').forEach((row) => {
      row.classList.toggle('is_selected', row.dataset.conversationId === String(conversationId));
    });
    try {
      const data = await requestJson(`/api/messages/inbox/${encodeURIComponent(conversationId)}`);
      if (String(selectedConversationId) === String(conversationId)) {
        renderThread(data);
        await requestJson(`/api/messages/inbox/${encodeURIComponent(conversationId)}/read`, { method: 'POST' });
        list.querySelector(`[data-conversation-id="${CSS.escape(String(conversationId))}"]`)?.classList.remove('is_unread');
        await refreshBadge();
      }
      setStatus('');
    } catch (error) {
      setStatus(error.message || 'Could not load this conversation.', true);
    }
  }

  async function loadInbox({ keepSelection = true, targetConversationId = null, draft = '' } = {}) {
    list.innerHTML = '<p class="customer_messages_state">Loading conversations…</p>';
    try {
      const data = await requestJson('/api/messages/inbox?limit=50');
      updateBadge(data.unread_count || 0);
      renderList(data.items || []);
      if (!data.items?.length) {
        selectedConversationId = null;
        threadHead.textContent = 'Select a conversation';
        threadContent.innerHTML = '<p class="customer_messages_state">Customer conversations will appear here.</p>';
        composer.hidden = true;
        setStatus('');
        return;
      }
      const desiredConversationId = targetConversationId != null
        ? targetConversationId
        : keepSelection ? selectedConversationId : null;
      let selected = desiredConversationId != null
        ? data.items.find((item) => String(item.conversation_id) === String(desiredConversationId))
        : null;
      if (desiredConversationId != null && !selected) {
        const detail = await requestJson(`/api/messages/inbox/${encodeURIComponent(desiredConversationId)}`);
        const conversation = detail.conversation || {};
        selected = {
          conversation_id: conversation.conversation_id || desiredConversationId,
          tenant_id: conversation.tenant_id,
          property_id: conversation.property_id,
          customer_name: conversation.customer_name,
          business_name: conversation.business_name,
          property_name: conversation.property_name,
          unit_number: conversation.unit_number,
          last_message: detail.items?.length ? detail.items[detail.items.length - 1].body : '',
          last_message_at: detail.items?.length ? detail.items[detail.items.length - 1].created_at : null,
          unread: false,
        };
        data.items.unshift(selected);
        renderList(data.items);
      }
      const item = selected || data.items[0];
      await loadConversation(item.conversation_id);
      if (draft && canReply) {
        input.value = draft;
        input.focus();
      }
    } catch (error) {
      list.innerHTML = `<p class="customer_messages_state is_error">${escapeHtml(error.message || 'Could not load conversations.')}</p>`;
      setStatus(error.message || 'Could not load conversations.', true);
    }
  }

  async function openInbox(options = {}) {
    overlay.hidden = false;
    document.body.classList.add('customer_messages_open');
    openButton.setAttribute('aria-expanded', 'true');
    let targetConversationId = null;
    try {
      if (options.tenantId != null) {
        const opened = await requestJson('/api/messages/inbox/open', {
          method: 'POST',
          body: JSON.stringify({ tenant_id: options.tenantId, property_id: options.propertyId }),
        });
        targetConversationId = opened.conversation_id;
      }
      await loadInbox({
        keepSelection: false,
        targetConversationId,
        draft: options.draft || '',
      });
    } catch (error) {
      list.innerHTML = `<p class="customer_messages_state is_error">${escapeHtml(error.message || 'Could not open this tenant conversation.')}</p>`;
      setStatus(error.message || 'Could not open this tenant conversation.', true);
    }
    if (refreshTimer) window.clearInterval(refreshTimer);
    refreshTimer = window.setInterval(() => {
      if (overlay.hidden) return;
      loadInbox({ keepSelection: true });
    }, 20000);
    closeButton.focus();
  }

  function closeInbox() {
    overlay.hidden = true;
    document.body.classList.remove('customer_messages_open');
    openButton.setAttribute('aria-expanded', 'false');
    if (refreshTimer) window.clearInterval(refreshTimer);
    refreshTimer = null;
    openButton.focus();
  }

  openButton.addEventListener('click', openInbox);
  closeButton.addEventListener('click', closeInbox);
  overlay.addEventListener('click', (event) => {
    if (event.target === overlay) closeInbox();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !overlay.hidden) closeInbox();
  });
  refreshButton.addEventListener('click', () => loadInbox({ keepSelection: true }));
  list.addEventListener('click', (event) => {
    const row = event.target.closest('[data-conversation-id]');
    if (row) loadConversation(row.dataset.conversationId);
  });
  composer.addEventListener('submit', async (event) => {
    event.preventDefault();
    const body = input.value.trim();
    if (!body || !selectedConversationId || sendButton.disabled) return;
    sendButton.disabled = true;
    setStatus('Sending…');
    try {
      await requestJson(`/api/messages/inbox/${encodeURIComponent(selectedConversationId)}`, {
        method: 'POST',
        body: JSON.stringify({ body }),
      });
      input.value = '';
      await loadConversation(selectedConversationId);
      setStatus('');
      await loadInbox({ keepSelection: true });
    } catch (error) {
      setStatus(error.message || 'Unable to send the message.', true);
    } finally {
      sendButton.disabled = false;
    }
  });

  window.UOMSCustomerMessages = {
    canReply,
    openForTenant: (options) => openInbox(options || {}),
  };
  refreshBadge();
  badgeTimer = window.setInterval(refreshBadge, 30000);
})();
