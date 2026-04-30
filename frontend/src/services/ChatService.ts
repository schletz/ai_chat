import { api } from '../api';

export interface ChatMessage {
    /** Real wall-clock timestamp assigned by the server. Used for storage operations (e.g. delete). */
    timestamp: number;
    role: 'user' | 'assistant';
    content: string;
    /** True for agent-initiated steering messages (director/plot/summary/intro). Rendered collapsed behind an icon. */
    is_agent?: boolean;
    /** Marks the start of the current scene; history may be read only from here onwards (excluding this message). */
    last_scene_message?: boolean;
}

/**
 * Payload returned after the assistant has produced a reply.
 */
export interface ChatSendResponse {
    role: 'assistant';
    content: string;
    total_tokens: number;
}

export class ChatService {
    private characterName: string;

    constructor(characterName: string) {
        this.characterName = characterName;
    }

    /**
     * Retrieves chat history starting from a given timestamp, optionally including raw debug messages.
     */
    async getHistory(fromTimestamp: number = 0, debug: boolean = false): Promise<ChatMessage[]> {
        try {
            const response = await api.get(`/characters/${this.characterName}/chat`, {
                params: { fromTimestamp, debug }
            });

            const chatArray = response.data;
            return Array.isArray(chatArray) ? chatArray : [];
        } catch (error) {
            console.error("Error loading chat history:", error);
            return [];
        }
    }

    /**
     * Sends a user message to the character and returns the assistant's reply.
     */
    async sendMessage(message: string, signal?: AbortSignal): Promise<ChatSendResponse> {
        const response = await api.post<ChatSendResponse>(
            `/characters/${this.characterName}/chat`,
            { message },
            { signal }
        );
        return response.data;
    }

    /**
     * Deletes a specific chat message by its timestamp.
     */
    async deleteMessage(timestamp: number): Promise<void> {
        await api.delete(`/characters/${this.characterName}/chat/${timestamp}`);
    }

    /**
     * Sets or clears the ``last_scene_message`` flag of a chat message.
     */
    async setLastSceneMessage(timestamp: number, lastSceneMessage: boolean): Promise<void> {
        await api.patch(`/characters/${this.characterName}/chat/${timestamp}/scene`, {
            last_scene_message: lastSceneMessage,
        });
    }

    /**
     * Deletes the entire chat history for the character in a single request.
     */
    async deleteAllMessages(): Promise<void> {
        await api.delete(`/characters/${this.characterName}/chat/messages`);
    }

    /**
     * Updates the textual content of an existing chat message.
     */
    async updateMessage(timestamp: number, content: string): Promise<void> {
        await api.patch(`/characters/${this.characterName}/chat/${timestamp}`, { content });
    }

    /**
     * Sends a director instruction that steers the roleplay without triggering inference.
     */
    async sendDirectorMessage(message: string): Promise<void> {
        await api.post(`/characters/${this.characterName}/chat/director`, { message });
    }

    /**
     * Clears the character's current sticky note via the plot-insert endpoint.
     */
    async clearPlot(): Promise<void> {
        await api.post(`/characters/${this.characterName}/chat/plot/insert`, { message: "" });
    }

    /**
     * Asks the backend to generate a director plot and store it as the character's plot.
     */
    async generateDirectorPlot(signal?: AbortSignal): Promise<void> {
        await api.post(`/characters/${this.characterName}/chat/plot/generate`, undefined, { signal });
    }

    /**
     * Asks the backend to summarize the current session and append a summary entry.
     */
    async generateSummary(signal?: AbortSignal): Promise<string> {
        const response = await api.post<{ message: string; summary: string }>(
            `/characters/${this.characterName}/chat/summary/generate`,
            undefined,
            { signal }
        );
        return response.data.summary;
    }

    /**
     * Requests an assistant turn from the backend on top of the existing history.
     */
    async requestAssistantMessage(signal?: AbortSignal): Promise<ChatSendResponse> {
        const response = await api.post<ChatSendResponse>(
            `/characters/${this.characterName}/chat/assistant`,
            undefined,
            { signal }
        );
        return response.data;
    }

    /**
     * Asks the backend to turn a user idea into a plot instruction and store it as a director message.
     */
    async generateIdea(idea: string, signal?: AbortSignal): Promise<{ idea: string; is_error?: boolean }> {
        const response = await api.post<{ message: string; idea: string; is_error?: boolean }>(
            `/characters/${this.characterName}/chat/idea/generate`,
            { idea },
            { signal }
        );
        return { idea: response.data.idea, is_error: response.data.is_error };
    }

    /**
     * Inserts a manually authored assistant message without triggering inference.
     */
    async addAssistantMessage(message: string): Promise<void> {
        await api.post(`/characters/${this.characterName}/chat/assistant/insert`, { message });
    }

    /**
     * Inserts a user message into the chat history without triggering inference.
     */
    async addUserMessage(message: string): Promise<void> {
        await api.post(`/characters/${this.characterName}/chat/user/insert`, { message });
    }

    /**
     * Fetches the assembled context of the current chat session as a single string.
     */
    async getContext(): Promise<string> {
        const response = await api.get<{ context: string }>(
            `/characters/${this.characterName}/chat/context`
        );
        return response.data.context;
    }
}
