"""Phase 0 scaffolding tests: conversation CRUD, RBAC, providers, and the
feature-gated message endpoint with its honest engine-unavailable stub."""


class TestConversationCrud:
    def test_create_list_get(self, client, ai_user):
        created = client.post(
            "/ai_assistant/conversations",
            json={"title": "Quarterly numbers"},
            headers=ai_user["headers"],
        )
        assert created.status_code == 201, created.text
        conversation_id = created.json()["id"]
        assert created.json()["title"] == "Quarterly numbers"

        listed = client.get("/ai_assistant/conversations", headers=ai_user["headers"])
        assert listed.status_code == 200
        assert conversation_id in [c["id"] for c in listed.json()["items"]]

        detail = client.get(
            f"/ai_assistant/conversations/{conversation_id}",
            headers=ai_user["headers"],
        )
        assert detail.status_code == 200
        assert detail.json()["messages"] == []
        assert detail.json()["pending_actions"] == []

    def test_rename_and_archive(self, client, ai_user):
        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()["id"]

        renamed = client.patch(
            f"/ai_assistant/conversations/{conversation_id}",
            json={"title": "Renamed"},
            headers=ai_user["headers"],
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Renamed"

        archived = client.patch(
            f"/ai_assistant/conversations/{conversation_id}",
            json={"archived": True},
            headers=ai_user["headers"],
        )
        assert archived.status_code == 200
        assert archived.json()["archived_at"] is not None

        # Archived conversations drop out of the default listing…
        default_listing = client.get(
            "/ai_assistant/conversations", headers=ai_user["headers"]
        ).json()["items"]
        assert conversation_id not in [c["id"] for c in default_listing]
        # …and come back with include_archived.
        full_listing = client.get(
            "/ai_assistant/conversations?include_archived=true",
            headers=ai_user["headers"],
        ).json()["items"]
        assert conversation_id in [c["id"] for c in full_listing]


class TestOwnershipAndRbac:
    def test_conversations_are_private_within_a_company(
        self, client, ai_user, ai_user_b
    ):
        """Same tenant is NOT enough — a conversation is personal, and even its
        existence is private, hence 404 rather than 403."""
        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()["id"]

        response = client.get(
            f"/ai_assistant/conversations/{conversation_id}",
            headers=ai_user_b["headers"],
        )
        assert response.status_code == 404

        listing = client.get(
            "/ai_assistant/conversations", headers=ai_user_b["headers"]
        ).json()["items"]
        assert conversation_id not in [c["id"] for c in listing]

    def test_no_group_means_no_access(self, client, no_group_user):
        assert (
            client.post(
                "/ai_assistant/conversations",
                json={},
                headers=no_group_user["headers"],
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/ai_assistant/conversations", headers=no_group_user["headers"]
            ).status_code
            == 403
        )


class TestProviders:
    def test_listing_reflects_configuration(self, client, ai_user):
        response = client.get("/ai_assistant/providers", headers=ai_user["headers"])
        assert response.status_code == 200
        providers = {p["id"]: p for p in response.json()}
        assert set(providers) == {"ollama", "anthropic", "openai", "gemini"}
        # Ollama needs no key, only a base URL (defaulted) → available.
        assert providers["ollama"]["available"] is True
        assert providers["ollama"]["is_default"] is True
        # No cloud keys in the test env → honestly unavailable, and health is
        # never probed (nor pretended) for an unconfigured provider.
        assert providers["anthropic"]["available"] is False
        assert providers["anthropic"]["healthy"] is None
        # Available providers get a live verdict — a bool either way (True when
        # the dev ollama container is up, False when it isn't; never None).
        assert isinstance(providers["ollama"]["healthy"], bool)

    def test_a_user_cannot_pick_a_model_for_a_conversation(self, client, ai_user):
        """The model is the administrator's choice (Settings → Technical → AI
        Assistant); a provider sent with a conversation is ignored."""
        created = client.post(
            "/ai_assistant/conversations",
            json={"provider": "ollama"},
            headers=ai_user["headers"],
        )
        assert created.status_code == 201
        assert created.json()["provider"] is None
        changed = client.patch(
            f"/ai_assistant/conversations/{created.json()['id']}",
            json={"provider": "ollama"},
            headers=ai_user["headers"],
        )
        assert changed.status_code == 200
        assert changed.json()["provider"] is None


class TestCompanyModel:
    def test_only_an_administrator_sets_the_model(self, client, ai_user):
        assert (
            client.get("/ai_assistant/settings", headers=ai_user["headers"]).status_code
            == 403
        )
        assert (
            client.put(
                "/ai_assistant/settings",
                json={"provider": "ollama"},
                headers=ai_user["headers"],
            ).status_code
            == 403
        )

    def test_unknown_or_unconfigured_models_are_refused(
        self, client, db, ai_admin_user, seeded_company
    ):
        from api.v1.ai_assistant.services import company_provider

        headers = ai_admin_user["headers"]
        for provider in ("skynet", "anthropic"):  # anthropic: no key in tests
            response = client.put(
                "/ai_assistant/settings", json={"provider": provider}, headers=headers
            )
            assert response.status_code == 422, provider

        chosen = client.put(
            "/ai_assistant/settings", json={"provider": "ollama"}, headers=headers
        )
        assert chosen.status_code == 200, chosen.text
        assert chosen.json()["provider"] == "ollama"
        assert {p["id"] for p in chosen.json()["providers"]} >= {"ollama", "anthropic"}
        assert company_provider(db, seeded_company.id) == "ollama"

        cleared = client.put(
            "/ai_assistant/settings", json={"provider": None}, headers=headers
        )
        assert cleared.json()["provider"] is None
        assert company_provider(db, seeded_company.id) is None


class TestMessages:
    def test_feature_flag_gates_the_spend_path(self, client, ai_user, monkeypatch):
        """With FEATURE_AI_ASSISTANT off, conversations can be managed (above)
        but the one endpoint that would spend tokens is 403. Pinned explicitly
        rather than assuming the deployment default — the dev .env may have the
        flag on."""
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", False)
        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()["id"]
        response = client.post(
            f"/ai_assistant/conversations/{conversation_id}/messages",
            json={"content": "hello"},
            headers=ai_user["headers"],
        )
        assert response.status_code == 403

    def test_turn_runs_end_to_end(self, client, ai_user, monkeypatch, fake_llm):
        """Flag on → 202 → Celery (eager) → agent loop against the scripted
        provider → persisted answer, provenance, usage, and auto-title."""
        from api.v1.ai_assistant.llm.types import CompletionResult, Usage
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset(
            [
                CompletionResult(
                    text="Rooms 101 and 104 are free all week.",
                    stop_reason="end_turn",
                    usage=Usage(input_tokens=20, output_tokens=9),
                    provider="fake",
                    model="scripted",
                )
            ]
        )

        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()["id"]
        accepted = client.post(
            f"/ai_assistant/conversations/{conversation_id}/messages",
            json={"content": "what rooms are free next week?"},
            headers=ai_user["headers"],
        )
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["conversation_id"] == conversation_id

        detail = client.get(
            f"/ai_assistant/conversations/{conversation_id}",
            headers=ai_user["headers"],
        ).json()
        roles = [m["role"] for m in detail["messages"]]
        assert roles == ["user", "assistant"]
        answer = detail["messages"][1]
        assert answer["content"] == "Rooms 101 and 104 are free all week."
        assert answer["error"] is None
        assert answer["provider"] == "fake"
        assert answer["output_tokens"] == 9
        # First turn names the thread from the user's words.
        assert detail["title"] == "what rooms are free next week?"

    def test_provider_outage_persists_an_honest_error(
        self, client, ai_user, monkeypatch, fake_llm
    ):
        """All providers failing must end as a persisted error message the
        client can render — never a silently vanished turn."""
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        fake_llm.reset([])  # script exhausted → provider raises IndexError

        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()["id"]
        client.post(
            f"/ai_assistant/conversations/{conversation_id}/messages",
            json={"content": "hello"},
            headers=ai_user["headers"],
        )
        detail = client.get(
            f"/ai_assistant/conversations/{conversation_id}",
            headers=ai_user["headers"],
        ).json()
        assert detail["messages"][-1]["role"] == "assistant"
        assert detail["messages"][-1]["error"] is not None

    def test_archived_conversation_refuses_messages(self, client, ai_user, monkeypatch):
        from core.config import config

        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)

        conversation_id = client.post(
            "/ai_assistant/conversations", json={}, headers=ai_user["headers"]
        ).json()["id"]
        client.patch(
            f"/ai_assistant/conversations/{conversation_id}",
            json={"archived": True},
            headers=ai_user["headers"],
        )
        response = client.post(
            f"/ai_assistant/conversations/{conversation_id}/messages",
            json={"content": "hello"},
            headers=ai_user["headers"],
        )
        assert response.status_code == 409


class TestPendingActions:
    def test_listing_is_empty_until_phase_3(self, client, ai_user):
        response = client.get(
            "/ai_assistant/pending-actions", headers=ai_user["headers"]
        )
        assert response.status_code == 200
        assert response.json() == []
