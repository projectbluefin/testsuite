@smoke_suite
Feature: App accessibility tree probe (throwaway spike, not for merge)
  Launches each listed desktop application that the image ships, writes its
  accessibility tree to app-trees.txt in the results artifact, then closes it.
  Read-only: nothing inside an application is activated and nothing is typed.
  It carries no image-family tag and no app tag, so it runs on both Dakota and
  Utah. The file name sorts last in its shard.

  @app_tree_probe
  Scenario: Record the accessibility tree of each default application
    * the app tree probe records the accessibility tree of each default application
