package api

import (
	"net/http"

	"anu.xxx/colly/app/models"
	"anu.xxx/colly/app/utils"

	"github.com/gin-gonic/gin"
)

type ChatGPTController struct{}

func (ctrl *ChatGPTController) PostChat() gin.HandlerFunc {
	return func(ctx *gin.Context) {

		models := models.ChatGPT{}
		input := utils.ParseForm(ctx)

		if resp, err := models.PostChat(input["id"].(string), input["content"].(string)); err != nil {
			ctx.JSON(http.StatusOK, err.Error())
		} else {
			ctx.JSON(http.StatusOK, resp)
		}
	}
}
