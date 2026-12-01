variable "project_id" {
  description = "Target Google Cloud project ID for WattWise deployment."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Cloud Run and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "container_image" {
  description = "Artifact Registry container image URI for the WattWise ADK server."
  type        = string
}

variable "gemini_api_key_secret_name" {
  description = "Secret Manager secret ID storing the Gemini API key."
  type        = string
  default     = "wattwise-gemini-api-key"
}

variable "fast_model" {
  description = "Fast Gemini model for routing and tool execution."
  type        = string
  default     = "gemini-2.5-flash"
}

variable "reasoning_model" {
  description = "Reasoning Gemini model for arbitrage planning."
  type        = string
  default     = "gemini-2.5-pro"
}
