package models

import (
	"errors"
	"log"
	"os"

	"anu.xxx/colly/app/utils"
)

type ChatGPT struct{}

func (model *ChatGPT) PostChat(conversationId string, content string) (map[string]any, error) {
	apiEndpoint := "https://api.openai.com/v1/chat/completions"

	gptModel := os.Getenv("GPT_MODEL")
	contentSystem := os.Getenv("GPT_SYSTEM")
	apiKey := os.Getenv("GPT_KEY")

	var Conversation map[string]map[string]any = make(map[string]map[string]any)

	Conversation[conversationId] = map[string]any{
		"model": gptModel,
		"messages": []map[string]string{
			{
				"role":    "system",
				"content": contentSystem,
			},
			{
				"role":    "user",
				"content": content,
			},
		},
	}

	response := utils.PostJson(Conversation[conversationId], apiEndpoint, apiKey)

	if err := response.(map[string]any)["error"]; err != nil {
		log.Printf("[error] PostChat: %v", err)
		return nil, errors.New(err.(map[string]any)["message"].(string))
	}

	return response.(map[string]any), nil
}
