import { api } from '../api';

/** Valid per-character reasoning effort levels ("off" disables reasoning). */
export type ReasoningEffort = "off" | "low" | "medium" | "high" | "xhigh";

/**
 * Represents a character configuration for the application.
 */
export interface Character {
    name: string;
    character_name?: string;
    user_name?: string;
    system_prompt: string;
    intro?: string;
    /** Controls whether the <intro> block is sent in the chat to the LLM (default: true). */
    send_intro?: boolean;
    plot?: string;
    /** System prompt of the plot generation; empty falls back to the backend default. */
    plot_generation_system_prompt?: string;
    /** User content of the plot generation, sent after the context; empty falls back to the backend default. */
    plot_generation_content?: string;
    sticky_note?: string;
    sticky_note_pos?: number | null;
    /** Instruction triggering the summary; empty falls back to the backend default. */
    summarize_prompt?: string;
    /** System prompt turning a user idea into an instruction; empty falls back to the backend default. */
    idea_generation_system_prompt?: string;
    /** User content placed between the context and the user's idea; empty falls back to the backend default. */
    idea_generation_content?: string;
    /** Reasoning effort level sent to the LLM ("off" disables reasoning; null/undefined uses the server default). */
    reasoning_effort?: ReasoningEffort | null;
    /** Whether stored reasoning_content from past turns is sent to the LLM. */
    preserve_thinking?: boolean;
    answer_count?: number | null;
    full_history_for_last_n?: number | null;
    cap_history?: number | null;
}

/**
 * Service responsible for managing and retrieving character data.
 */
export class CharacterListService {
    /**
     * Fetches the complete list of characters from the backend API.
     * @returns A promise resolving to an array of Character objects.
     */
    async getCharacters(): Promise<Character[]> {
        const response = await api.get('/characters');
        return response.data.characters;
    }
}
