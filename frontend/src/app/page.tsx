"use client";

import { useState } from "react";
import { ChatHeader } from "@/components/ChatHeader";
import { ChatInput } from "@/components/ChatInput";
import { ChatWindow } from "@/components/ChatWindow";
import { SettingsDialog } from "@/components/SettingsDialog";
import { Sidebar } from "@/components/Sidebar";
import { useChat } from "@/hooks/useChat";
import { useHealth } from "@/hooks/useHealth";
import { formatModel } from "@/lib/format";

export default function Page() {
  const health = useHealth();
  const chat = useChat(health);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const model = formatModel(health.model);
  const { thread } = chat;

  return (
    <div className="flex h-dvh overflow-hidden">
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        conversations={chat.conversations}
        listStatus={chat.listState.status}
        listError={chat.listState.error}
        activeId={chat.activeId}
        connection={health.connection}
        onSelect={(id) => {
          chat.select(id);
          setSidebarOpen(false);
        }}
        onNewChat={() => {
          chat.newChat();
          setSidebarOpen(false);
        }}
        onRetryList={chat.retryConversations}
        onOpenSettings={() => {
          setSidebarOpen(false);
          setSettingsOpen(true);
        }}
      />

      <main className="flex min-w-0 flex-1 flex-col">
        <ChatHeader
          title={chat.activeConversation?.name ?? "New chat"}
          model={model}
          onOpenSidebar={() => setSidebarOpen(true)}
        />
        <ChatWindow
          key={chat.activeId ?? "new"}
          thread={thread}
          model={model}
          onRetry={chat.retry}
          onReload={chat.reloadActive}
        />
        <ChatInput
          value={chat.draft}
          onChange={chat.setDraft}
          onSubmit={() => void chat.send(chat.draft)}
          sending={thread.sending}
          disabled={thread.load !== "ready"}
        />
      </main>

      <SettingsDialog
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        model={model}
        connection={health.connection}
        onRecheck={() => void health.recheck()}
      />
    </div>
  );
}
