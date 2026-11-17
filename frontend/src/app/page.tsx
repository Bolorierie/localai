"use client";

import { useEffect, useRef, useState } from "react";
import { ChatHeader } from "@/components/ChatHeader";
import { ChatInput } from "@/components/ChatInput";
import { ChatWindow } from "@/components/ChatWindow";
import { Home } from "@/components/Home";
import { KoiPond } from "@/components/KoiPond";
import { PhotosPage } from "@/components/PhotosPage";
import { SettingsDialog } from "@/components/SettingsDialog";
import { Sidebar } from "@/components/Sidebar";
import { WorkshopPage } from "@/components/WorkshopPage";
import { useAiSettings } from "@/hooks/useAiSettings";
import { useChat } from "@/hooks/useChat";
import { useHealth } from "@/hooks/useHealth";
import { useKoiPond } from "@/hooks/useKoiPond";
import { formatModel } from "@/lib/format";

type View = "chat" | "photos" | "workshop";

export default function Page() {
  const health = useHealth();
  const chat = useChat(health);
  const ai = useAiSettings(() => void health.recheck());
  const [view, setView] = useState<View>("chat");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const koiPond = useKoiPond();

  // Links like /?view=photos, /?chat=latest or /?settings=open (the Workshop's screenshots use them).
  const wantsLatestChat = useRef(false);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const wanted = params.get("view");
    if (wanted === "photos" || wanted === "workshop") setView(wanted);
    wantsLatestChat.current = params.get("chat") === "latest";
    if (params.get("settings") === "open") setSettingsOpen(true);
  }, []);
  useEffect(() => {
    if (wantsLatestChat.current && chat.conversations.length > 0) {
      wantsLatestChat.current = false;
      chat.select(chat.conversations[0].id);
    }
  }, [chat]);

  const model = ai.models?.current.label ?? health.label ?? formatModel(health.model);
  const local = ai.models?.current.local ?? health.local;
  const { thread } = chat;
  // A new chat with nothing in it yet shows the home screen.
  const showHome = chat.activeId === null && thread.messages.length === 0 && !thread.sending;

  const openChat = (id: number) => {
    setView("chat");
    chat.select(id);
  };

  const title =
    view === "photos"
      ? "Photos"
      : view === "workshop"
        ? "Workshop"
        : showHome
          ? "Home"
          : (chat.activeConversation?.name ?? "New chat");

  return (
    <div className="flex h-dvh overflow-hidden">
      {koiPond && <KoiPond />}
      <Sidebar
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        conversations={chat.conversations}
        listStatus={chat.listState.status}
        listError={chat.listState.error}
        activeId={chat.activeId}
        view={view}
        connection={health.connection}
        onSelect={(id) => {
          openChat(id);
          setSidebarOpen(false);
        }}
        onNewChat={() => {
          setView("chat");
          chat.newChat();
          setSidebarOpen(false);
        }}
        onOpenPhotos={() => {
          setView("photos");
          setSidebarOpen(false);
        }}
        onOpenWorkshop={() => {
          setView("workshop");
          setSidebarOpen(false);
        }}
        onRetryList={chat.retryConversations}
        onOpenSettings={() => {
          setSidebarOpen(false);
          setSettingsOpen(true);
        }}
      />

      <main data-pond className="flex min-w-0 flex-1 flex-col">
        <ChatHeader title={title} model={model} local={local} ai={ai} onOpenSidebar={() => setSidebarOpen(true)} />
        {view === "photos" ? (
          <PhotosPage />
        ) : view === "workshop" ? (
          <WorkshopPage model={model} local={local} />
        ) : showHome ? (
          <Home
            model={model}
            local={local}
            connection={health.connection}
            onAsk={(text) => void chat.send(text)}
            onDraft={chat.setDraft}
            onOpenConversation={openChat}
            onOpenPhotos={() => setView("photos")}
          />
        ) : (
          <ChatWindow
            key={chat.activeId ?? "new"}
            thread={thread}
            model={model}
            local={local}
            onRetry={chat.retry}
            onDecide={(message, decision) => void chat.decide(message, decision)}
            onReload={chat.reloadActive}
          />
        )}
        {view === "chat" && (
          <ChatInput
            value={chat.draft}
            onChange={chat.setDraft}
            onSubmit={() => void chat.send(chat.draft)}
            onStop={chat.stop}
            sending={thread.sending}
            disabled={thread.load !== "ready"}
          />
        )}
      </main>

      <SettingsDialog
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        model={model}
        local={local}
        connection={health.connection}
        onRecheck={() => void health.recheck()}
        ai={ai}
      />
    </div>
  );
}
