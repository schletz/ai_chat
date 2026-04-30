import { api } from '../api';

export interface SystemModel {
    id: string;
    url: string;
    model?: string;
}

export interface SystemModelsResponse {
    active_model_id: string;
    models: SystemModel[];
}

/**
 * Wraps the server-wide ``/system`` endpoints that are not bound to a specific
 * character, such as listing and switching active LLM endpoints.
 */
export class SystemService {
    async getModels(): Promise<SystemModelsResponse> {
        const response = await api.get<SystemModelsResponse>('/system/models');
        return response.data;
    }

    async changeModel(modelId: string): Promise<void> {
        await api.post('/system/model', { model_id: modelId });
    }
}
