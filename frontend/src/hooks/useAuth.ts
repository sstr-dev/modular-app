import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"

import {
  type Body_login_login_access_token as AccessToken,
  LoginService,
  type UserMePublic,
  type UserRegister,
  UsersService,
} from "@/client"
import { client } from "@/client/client.gen"
import { handleError } from "@/utils"
import useCustomToast from "./useCustomToast"

const isLoggedIn = () => {
  return localStorage.getItem("access_token") !== null
}

export const hasPermission = (
  user: UserMePublic | null | undefined,
  permission: string,
): boolean =>
  !!user?.is_active &&
  (user.is_superuser === true ||
    user.permissions.includes(permission) ||
    (permission.startsWith("apps:launch:") &&
      permission.length > "apps:launch:".length &&
      user.permissions.includes("apps:launch:*")))

const useAuth = () => {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { showErrorToast } = useCustomToast()

  const { data: user } = useQuery<UserMePublic | null, Error>({
    queryKey: ["currentUser"],
    queryFn: async () => (await UsersService.readUserMe()).data,
    enabled: isLoggedIn(),
  })

  const signUpMutation = useMutation({
    mutationFn: (data: UserRegister) =>
      UsersService.registerUser({ body: data }),
    onSuccess: () => {
      navigate({ to: "/login" })
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["users"] })
    },
  })

  const login = async (data: AccessToken) => {
    const response = await LoginService.loginAccessToken({
      body: data,
    })
    localStorage.setItem("access_token", response.data.access_token)
    queryClient.clear()
  }

  const loginMutation = useMutation({
    mutationFn: login,
    onSuccess: () => {
      navigate({ to: "/" })
    },
    onError: handleError.bind(showErrorToast),
  })

  const logout = async () => {
    try {
      await client.request({
        url: "/api/v1/login/logout",
        method: "POST",
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      })
    } catch {
      showErrorToast(
        "Server logout could not be confirmed. The local session was cleared.",
      )
    } finally {
      localStorage.removeItem("access_token")
      queryClient.clear()
      navigate({ to: "/login" })
    }
  }

  return {
    signUpMutation,
    loginMutation,
    logout,
    user,
    can: (permission: string) => hasPermission(user, permission),
  }
}

export { isLoggedIn }
export default useAuth
