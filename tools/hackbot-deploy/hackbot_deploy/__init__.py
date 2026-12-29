"""Deploy tooling for hackbot agents.

Three pieces, one per module:

- :mod:`hackbot_deploy.schema`: the ``[deploy]`` table of an agent's
  ``hackbot.toml``.
- :mod:`hackbot_deploy.manifest`: reads each agent's ``[deploy]`` table, and
  the version of each agent and service, from the repository.
- :mod:`hackbot_deploy.deploy`: records what an environment should run, which
  the Terraform in mozilla/webservices-infra applies.
"""
