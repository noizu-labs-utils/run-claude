defmodule RunClaudeWeb.ApplicationTest do
  use ExUnit.Case, async: false

  test "publishes the endpoint secret when SECRET_KEY_BASE is unset or empty" do
    prior = System.get_env("SECRET_KEY_BASE")

    on_exit(fn ->
      case prior do
        nil -> System.delete_env("SECRET_KEY_BASE")
        value -> System.put_env("SECRET_KEY_BASE", value)
      end
    end)

    System.delete_env("SECRET_KEY_BASE")
    RunClaudeWeb.Application.publish_secret_key_base()

    expected = (Application.get_env(:run_claude_web, RunClaudeWeb.Endpoint) || [])[:secret_key_base]
    assert is_binary(expected) and expected != ""
    assert System.get_env("SECRET_KEY_BASE") == expected

    # A whitespace-only value counts as missing — publish the configured secret.
    System.put_env("SECRET_KEY_BASE", "   ")
    RunClaudeWeb.Application.publish_secret_key_base()
    assert System.get_env("SECRET_KEY_BASE") == expected

    # An explicitly set value always wins over the configured secret.
    System.put_env("SECRET_KEY_BASE", "explicit-value")
    RunClaudeWeb.Application.publish_secret_key_base()
    assert System.get_env("SECRET_KEY_BASE") == "explicit-value"
  end
end
