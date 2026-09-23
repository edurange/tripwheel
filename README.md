# tripwheel

`tripwheel` is a Python package for compositional execution planning and application-service coordination. It represents executable behavior independently from the mechanisms used to realize that behavior, allowing the same planning vocabulary to describe one-off execution, persistent activity, and the realization of application services.

An execution plan describes states and the transitions between them. Transitions carry actions and may be constrained by guards, offered by level- or edge-triggered conditions, or associated with executable behavior. Plans may also classify states and transitions into semantic groups without making those classifications part of the underlying graph identity. Service coordination builds on this model by assigning application-level meaning to plans without defining a service in terms of a particular realization mechanism such as an operating-system process.

## Namesake

A "trip wheel" is a timing and control mechanism used in mechanical mills. Trip wheels trigger different mechanisms of the mill relative to one another: opening a chute when a millstone is ready to accept more grain, for example, or moving a saw when timber arrives on a conveyor. Trip wheels were cousins to early calculating engines, belonging to a long tradition of mechanical control systems that coordinated the operation of machinery and presaged electronic computing.

The name `tripwheel` was selected to recognize the legacy of machinists and millwrights, whose work preceded modern computer engineering. It serves as a reminder that computing grew from a much older tradition of practical ingenuity: craftspeople creating complex systems through careful coordination of simple mechanisms.

## Status

`tripwheel` is under active development. The current implementation provides the structural representation of execution plans, proposition-based guards and triggers, runtime transition selection, semantic grouping of plan states and transitions, and the initial abstractions for executable behavior.

Local process execution is the first realization mechanism under development. `tripwheel` already distinguishes declarative execution atoms from their runtime realizations, but execution atoms are not yet integrated into the general plan runtime. The application-service coordination layer described below is likewise still being developed.

## Motivation

Application coordination frequently combines several concerns that need not share the same representation. A system may need to describe what execution states and transitions are meaningful, determine when progression is permitted, realize some transitions through processes or other executable mechanisms, and interpret portions of that execution as the lifecycle of an application service.

Treating these concerns as one process-management model makes the process itself the definition of the service and makes it difficult to reuse the planning machinery elsewhere. `tripwheel` instead treats execution planning as the more general abstraction. Process execution is one way to realize plan behavior, while service coordination adds application-level meaning to plans where a service requires it.

This separation also allows coordination logic to remain independent of the infrastructure being coordinated. `tripwheel` does not assume a particular message bus, data store, controller, or application framework. Those relationships belong to application composition.

## Plan model

A `Plan` is a directed graph of `PlanNode` states connected by `PlanArc` transitions. One node is designated as the initial state, and zero or more nodes may be designated as terminal states. The current node is the canonical state of a simple plan execution.

Each arc carries a `PlanAction`. An action identifies the semantic occurrence under which the transition may be taken; it does not prescribe where that occurrence comes from. An action may be requested by a caller, offered by a trigger, established through observation of an external condition, or supplied by another runtime mechanism.

A guard constrains whether an otherwise relevant transition may be taken. A trigger independently describes one source of the transition's action. Level triggers remain applicable while their condition is satisfied, while edge triggers represent a change from unsatisfied to satisfied. Keeping triggers and guards separate allows a condition that causes an action to be distinguished from conditions that determine whether the resulting transition is currently admissible.

Plans may also group nodes and arcs by semantic labels. Node groups classify states occupied by execution, while arc groups classify transitions. These classifications do not replace the identity of the underlying node or arc and may overlap where several interpretations of the same execution state are useful.

A plan may designate zero or more terminal nodes. Reaching a terminal node means that execution has structurally completed; merely having no currently applicable transition does not, because execution may instead be waiting for a guard or trigger condition. The reserved `terminal` node group is derived from the plan's terminal nodes rather than maintained as a second source of truth. Other semantic classifications such as `stopped` or `quiescent` need not imply terminality, since those states may still admit later control or re-entry.

## Propositions and interpretation

Guards and triggers use propositions whose logical structure is independent of the facts under which they are evaluated. A `Predicate` applied to terms forms an atomic proposition, while conjunction, disjunction, and negation compose propositions into larger conditions. The proposition itself does not determine its truth value; that value is supplied by an interpretation.

A `LogicalContext` combines an interpretation with a selected logic. A `Valuation` can assign values directly to atomic propositions, while a `FluentInterpretation` can obtain their current values from callable sources each time the proposition is evaluated. The same proposition may therefore be evaluated against changing runtime state without embedding that state into the plan or proposition representation.

Logical evaluation is not intrinsically limited to Python `bool`. A logic separates the algebra used to combine truth values from the criterion used to decide whether a resulting value is satisfied. Ordinary Boolean logic is the initial implementation, while the representation leaves room for other truth domains without requiring the planning vocabulary to change.

## Execution

`tripwheel` distinguishes declarative executable behavior from its runtime realization. An `ExecutionAtom` describes executable behavior associated with a plan transition, while an `Execution` represents a runtime realization created from that description.

A runtime realization need not have the same lifetime as the transition that creates it. An execution created while taking an arc may remain active after traversal has completed and the plan has entered later states. This keeps the declarative operation, its managed runtime realization, and any realization-specific resource such as an operating-system process as distinct levels of the execution model.

The initial realization is process-backed execution. A `ProcessExecutionAtom` describes a command, while `ProcessExecution` wraps the operating-system process created to perform it. Process identifiers, `subprocess` objects, and operating-system completion conventions therefore remain details of the process realization rather than becoming part of the general planning model.

This distinction is intended to leave room for other realization mechanisms without requiring the plan model or service model to be rewritten around them.

## Service coordination

A service is an application responsibility whose realization may be described by a plan. Treating a plan as a service realization adds concerns such as stable service identity, service-level controls, requirements involving other application state, and interpretation of execution states and outcomes in terms meaningful to the application.

A service is not synonymous with a process. A process-backed plan is the first practical realization used by `tripwheel`, but plans may eventually coordinate other forms of execution, including behavior that remains in-process or is realized through another external mechanism.

Likewise, execution state and service state are related but distinct. Detailed states in a plan may be classified into broader service meanings such as starting, running, stopping, or stopped without requiring those lifecycle labels to become the canonical states of the plan itself.

Plan actions and externally available service controls are separate concerns. An action may participate in the internal behavior of a plan without being exposed to callers, while a service may designate selected plan actions as requestable controls. Whether an exposed control is currently available follows from the applicable transitions of the plan rather than from a parallel collection of capability flags. For example, `restart` may label a transition that returns execution to an appropriate previously defined state; the action does not intrinsically mean beginning the entire plan again.

Requirements involving a service use the same proposition and plan machinery as other coordination conditions rather than introducing a separate service-dependency model. Service coordination adds application meaning to those requirements while leaving their logical and execution representation general.

A service identity is likewise independent of the mechanism that realizes or communicates with that service. A service need not have a process identity, message-bus identity, network address, or other realization-specific identity, even when an application convention chooses to associate those identities with one another.

## License

tripwheel is released under the MIT License. See `LICENSE` for details.
