# tripwheel

`tripwheel` is a Python package for compositional execution planning and application-service coordination. It represents executable behavior independently from the mechanisms used to realize that behavior, allowing the same planning vocabulary to describe one-off execution, persistent activity, and the realization of application services.

An execution plan describes states and the transitions between them. Transitions carry actions and may be constrained by guards, offered by level- or edge-triggered conditions, or associated with executable behavior. Plans may also classify states and transitions into semantic groups without making those classifications part of the underlying graph identity. Service coordination builds on this model by assigning application-level meaning to plans without defining a service in terms of a particular realization mechanism such as an operating-system process.

## Namesake

A "trip wheel" is a timing and control mechanism used in mechanical mills. Trip wheels trigger different mechanisms of the mill relative to one another: opening a chute when a millstone is ready to accept more grain, for example, or moving a saw when timber arrives on a conveyor. Trip wheels were cousins to early calculating engines, belonging to a long tradition of mechanical control systems that coordinated the operation of machinery and presaged electronic computing.

The name `tripwheel` was selected to recognize the legacy of machinists and millwrights, whose work preceded modern computer engineering. It serves as a reminder that computing grew from a much older tradition of practical ingenuity: craftspeople creating complex systems through careful coordination of simple mechanisms.

## Status

`tripwheel` is under active development. The current implementation provides the structural representation of execution plans, proposition-based guards and triggers, runtime transition selection, semantic grouping of plan states and transitions, and the initial abstractions for executable behavior.

Local process execution is the first concrete realization mechanism. A `ProcessExecutionAtom` declares a command and a `ProcessExecution` launches and controls the resulting child process. `RealizationRegistry` retains executions under stable `RealizationID` values. A `PlanArc` may carry a declarative `PlanEffect` to acquire a realization, operate on an existing one, or release its binding without terminating the execution. `PlanExecution` applies effects through an injected callback before entering the destination state, while `ProcessEffectHandler` supplies process acquisition, termination requests with or without waiting for process exit, and registry release. Failures to apply an effect and failures to commit the destination state afterward are reported separately. Automatic lifetime policies, continuous execution monitoring, and application-wide dependency management remain future capabilities. The current service interface supports exposed controls and service-state projection, while `Coordinator` registers services and ordinary plans across drivers.

## Motivation

Application coordination frequently combines several concerns that need not share the same representation. A system may need to describe what execution states and transitions are meaningful, determine when progression is permitted, realize some transitions through processes or other executable mechanisms, and interpret portions of that execution as the lifecycle of an application service.

Treating these concerns as one process-management model makes the process itself the definition of the service and makes it difficult to reuse the planning machinery elsewhere. `tripwheel` instead treats execution planning as the more general abstraction. Process execution is one way to realize plan behavior, while service coordination adds application-level meaning to plans where a service requires it.

This separation also allows coordination logic to remain independent of the infrastructure being coordinated. `tripwheel` does not assume a particular message bus, data store, controller, or application framework. Those relationships belong to application composition.

## Plan model

A `Plan` is a directed graph of `PlanNode` states connected by `PlanArc` transitions. One node is designated as the initial state, and zero or more nodes may be designated as terminal states. The current implementation uses one current node per `PlanExecution`; this is the first transition-dynamics model, not a requirement imposed on all future representations or traversal strategies.

Each arc carries a `PlanAction`. An action identifies the semantic occurrence under which the transition may be taken; it does not prescribe where that occurrence comes from. An action may be requested by a caller, offered by a trigger, established through observation of an external condition, or supplied by another runtime mechanism.

A guard constrains whether an otherwise relevant transition may be taken. A trigger independently describes one source of the transition's action. Level triggers remain applicable while their condition is satisfied, while edge triggers represent a change from unsatisfied to satisfied. Keeping triggers and guards separate allows a condition that causes an action to be distinguished from conditions that determine whether the resulting transition is currently admissible.

Plans may also group nodes and arcs by semantic labels. Node groups classify states occupied by execution, while arc groups classify transitions. These classifications do not replace the identity of the underlying node or arc and may overlap where several interpretations of the same execution state are useful.

A plan may designate zero or more terminal nodes. Reaching a terminal node means that execution has structurally completed; merely having no currently applicable transition does not, because execution may instead be waiting for a guard or trigger condition. The reserved `terminal` node group is derived from the plan's terminal nodes rather than maintained as a second source of truth. Other semantic classifications such as `stopped` or `quiescent` need not imply terminality, since those states may still admit later control or re-entry.

## Propositions and interpretation

Guards and triggers use propositions whose logical structure is independent of the facts under which they are evaluated. A `Predicate` applied to terms forms an atomic proposition, while `ConstantProposition` supplies a truth value directly. Conjunction, disjunction, and negation compose propositions into larger conditions. An atomic proposition obtains its value from an interpretation; a constant proposition does not require one to determine its value.

A `LogicalContext` combines an interpretation with a selected logic. A `Valuation` can assign values directly to atomic propositions, while a `FluentInterpretation` can obtain their current values from callable sources each time the proposition is evaluated. The same proposition may therefore be evaluated against changing runtime state without embedding that state into the plan or proposition representation.

Logical evaluation is not intrinsically limited to Python `bool`. A logic separates the algebra used to combine truth values from the criterion used to decide whether a resulting value is satisfied. Ordinary Boolean logic is the initial implementation, while the representation leaves room for other truth domains without requiring the planning vocabulary to change.

## Execution

A `PlanExecution` represents one ongoing traversal of a plan, while a driver manages progression for one or more plan executions. `SerialDriver` advances executions synchronously under a single caller. Its `poll_triggers()` method considers every managed execution once, while `notify_inputs_changed(changed_inputs)` reevaluates executions registered as dependent on the supplied logical input keys. Both operations can advance selected executions through triggered transitions. Separate drivers permit independent progression arrangements without implying concurrent execution. A `Coordinator` can register plans and services across multiple drivers and forward trigger polling or input-change notifications to each participating driver.

`tripwheel` distinguishes declarative executable behavior from runtime realization. `ExecutionAtom` is the declarative base and `Execution` is the base for runtime manifestations. A `PlanArc` may associate a `PlanEffect` with a transition: `AcquireRealization` identifies an execution atom and the `RealizationID` under which its execution is to be retained, `OperateRealization` specifies an operation on an already retained execution, and `ReleaseRealization` removes a binding by identity. These declarations do not prescribe an automatic lifetime policy. `PlanExecution` invokes one effect-application callback supplied by its containing runtime, without requiring every effect to use the same execution mechanism.

`RealizationRegistry` provides explicit binding, lookup, and release of executions by identity. Releasing a binding does not stop the execution, even if the process is still running. The first concrete execution pair is `ProcessExecutionAtom`, which declares a command, and `ProcessExecution`, which launches and controls an operating-system process. `ProcessAcquirer` checks the requested identity, creates a process execution, and registers it; if registration fails after launch, it cleans up the unregistered child. `ProcessEffectHandler` delegates acquisition to `ProcessAcquirer`, handles `OperateRealization` with `ProcessTerminationRequest` or `ProcessTermination`, and handles `ReleaseRealization` through the registry. `ProcessTerminationRequest` requests termination without waiting for process exit, while `ProcessTermination` also waits for exit, subject to an optional timeout. Termination does not implicitly release the binding. Process identifiers and `subprocess` objects remain implementation details of process-backed execution, not properties of the general plan model.

If an arc declares an effect without an installed callback, `PlanExecution` raises `PlanEffectMechanismMissingError`. If the callback raises an exception, the execution remains at its source node and raises `PlanEffectApplicationError`, preserving the original cause; externally applied effects are not automatically reversed. After a successful effect, the runtime commits the destination node and initializes its outgoing polled-edge trigger baselines. If baseline initialization fails, the committed transition is retained and `TriggerBaselineInitializationError` identifies the destination and completed arc. The driver reports both the successful transition and the subsequent exception. Missing baselines are initialized conservatively by later successful samples, without fabricating rising edges. The runtime does not automatically retry or roll back external effects, or choose a recovery transition. Optional transition-, node-, group-, plan-, or service-scoped lifetime policies remain future capabilities. Successful process creation also does not imply application-level readiness: a simple plan may have an `active` state without a separate detectable `starting` or `ready` state.

Process outcomes can be sampled without blocking through `ProcessExecution.poll_return_code()`. `ProcessReturnCodeSource` resolves a registered process execution by `RealizationID` and exposes its return code to callers, including fluent interpretations used by plan guards and triggers. The containing runtime remains responsible for deciding when observations are sampled and how their results should be interpreted. Exit status alone does not establish application readiness or determine whether an execution has failed relative to its intended lifecycle.

## Coordination results and observations

`SerialDriver.request_action()` attempts a specified plan action, returning a completed arc or `None` when a defined action is currently inapplicable. Requesting an action absent from the plan raises `PlanActionNotDefinedError`; exceptions arising during execution also propagate. Applications that need to inspect unsuccessful or exceptional outcomes without raising can use `request_action_result()`.

`CoordinationResult` distinguishes successful operations, nonexceptional failures, and captured execution exceptions through its `successes`, `failures`, and `exceptions` collections. Successful transitions are represented by `TransitionCompleted`, while currently inapplicable action requests produce `ActionInapplicable`. Trigger polling and input-change notifications return the same result type. They continue evaluating eligible executions after execution-local exceptions and raise collected exceptions by default; `raise_on_exception=False` instead returns them for inspection.

`SerialDriver.subscribe_observations()` provides independent, passive subscriptions to chronological observation records. These include action requests, completed transitions, inapplicable actions, and execution exceptions. Explicit requests and their outcomes carry correlated request identities. Subscribers retrieve buffered records through `drain()` and may stop recording through `close()`. Buffering is currently unbounded, without application callbacks during progression or asynchronous delivery.

## Service coordination

`ServiceDefinition` associates a plan with a stable application-service identity, exposed controls, and mappings from plan states and groups to service-level state labels. A `Service` binds that definition to one plan execution and delegates progression to its driver. Several services may therefore share a driver, and a driver may also manage ordinary plan executions that are not services. Higher-level service composition, continuing requirements, and lifecycle-management policies remain under development.

A service is not synonymous with a process. A process-backed plan is the first practical realization used by `tripwheel`, but plans may eventually coordinate other forms of execution, including behavior that remains in-process or is realized through another external mechanism.

Likewise, execution state and service state are related but distinct. Detailed states in a plan may be classified into broader service meanings such as starting, running, stopping, or stopped without requiring those lifecycle labels to become the canonical states of the plan itself. A separate startup/readiness state is optional; it should only be authored when the service provides a meaningful way to recognize that distinction.

Plan actions and externally available service controls are separate concerns. An action may participate in the internal behavior of a plan without being exposed to callers, while a service may designate selected plan actions as requestable controls. Whether an exposed control is currently available follows from the applicable transitions of the plan rather than from a parallel collection of capability flags. For example, `restart` may label a transition that returns execution to an appropriate previously defined state; the action does not intrinsically mean beginning the entire plan again.

Callers can inspect currently applicable transitions for a plan action through `SerialDriver.applicable_arcs()`, or the currently applicable exposed controls of a service through `Service.applicable_controls()`. These queries do not request progression or consume trigger history, and their results do not guarantee that the same actions will remain applicable when subsequently requested.

Requirements involving a service are intended to use the same proposition and plan machinery as other coordination conditions rather than introducing a separate service-dependency model. An application's logical interpretation can expose the observable state of another service as an atomic proposition, allowing it to be used by guards or triggers without combining all services into a single product-state graph. The initial service interface supports controls and state projection; automatic dependency management and application-wide composition remain future capabilities.

A service identity is likewise independent of the mechanism that realizes or communicates with that service. A service need not have a process identity, message-bus identity, network address, or other realization-specific identity, even when an application convention chooses to associate those identities with one another.

## License

tripwheel is released under the MIT License. See `LICENSE` for details.
